import json
import logging
import time
import urllib.error
import urllib.request
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.services import datajud_chave
from app.services.datajud_datas import ler_data
from app.models.jurimetria_dataset import JurimetriaDataset
from app.schemas.jurimetria_batch import BatchFiltroRequest, BatchResponse, ProcessoBatchResult

logger = logging.getLogger(__name__)

class DataJudBatchService:
    """
    Serviço para coleta em lote via DataJud (CNJ) com persistência e normalização
    """

    RATE_LIMIT_SECONDS = 0.5
    REQUEST_TIMEOUT_SECONDS = 60
    MAX_RETRIES = 3
    MAX_RESULT_WINDOW = 10_000

    @staticmethod
    def run_batch(db: Session, filtros: BatchFiltroRequest) -> BatchResponse:
        api_key = datajud_chave.atual()
        if not api_key:
            raise ValueError("DATAJUD_API_KEY não configurada no ambiente")

        base_url = f"https://api-publica.datajud.cnj.jus.br/api_publica_{filtros.tribunal_alias}/_search"
        requested_size = filtros.size or 100
        offset = 0

        total_processos = 0
        processos_processados = 0
        resultados: List[ProcessoBatchResult] = []

        while True:
            # Respeitar limite de janela de resultados do DataJud (from + size <= 10_000)
            if offset >= DataJudBatchService.MAX_RESULT_WINDOW:
                break

            remaining_window = DataJudBatchService.MAX_RESULT_WINDOW - offset
            page_size = min(requested_size, remaining_window)

            payload = DataJudBatchService._build_query(
                filtros=filtros,
                size=page_size,
                offset=offset,
            )
            response_data = DataJudBatchService._post_json(url=base_url, api_key=api_key, payload=payload)

            hits = response_data.get("hits", {}).get("hits", [])
            if total_processos == 0:
                total_processos = DataJudBatchService._extract_total(response_data)

            if not hits:
                break

            page_results, dataset_rows = DataJudBatchService._process_hits(filtros, hits)
            resultados.extend(page_results)
            processos_processados += len(page_results)

            DataJudBatchService._persist_page(db=db, filtros=filtros, dataset_rows=dataset_rows)

            offset += page_size
            if total_processos and offset >= total_processos:
                break

            time.sleep(DataJudBatchService.RATE_LIMIT_SECONDS)

        return BatchResponse(
            total_processos=total_processos,
            processos_processados=processos_processados,
            resultados=resultados
        )

    @staticmethod
    def _build_query(filtros: BatchFiltroRequest, size: int, offset: int) -> Dict[str, Any]:
        filters: List[Dict[str, Any]] = [
            {
                "range": {
                    "dataAjuizamento": {
                        "gte": filtros.data_inicio.isoformat(),
                        "lte": filtros.data_fim.isoformat()
                    }
                }
            }
        ]

        # No DataJud a classe fica em "classe.codigo"; "classeProcessual" não
        # existe no índice e o filtro nunca encontrava nada.
        if filtros.classe_processual:
            filters.append({"term": {"classe.codigo": filtros.classe_processual}})

        if filtros.assunto_codigo:
            filters.append({"term": {"assuntos.codigo": filtros.assunto_codigo}})

        return {
            "from": offset,
            "size": size,
            "track_total_hits": True,
            "sort": [
                {"dataAjuizamento": {"order": "asc"}},
                {"numeroProcesso.keyword": {"order": "asc"}}
            ],
            "query": {
                "bool": {
                    "filter": filters
                }
            }
        }

    @staticmethod
    def _post_json(
        url: str,
        api_key: str,
        payload: Dict[str, Any],
        timeout: int = REQUEST_TIMEOUT_SECONDS,
    ) -> Dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        last_error: Optional[Exception] = None
        renovou = False
        attempt = 0
        while attempt < DataJudBatchService.MAX_RETRIES:
            attempt += 1
            headers = {
                "Authorization": f"ApiKey {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            request = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(
                    request,
                    timeout=timeout,
                ) as response:
                    resultado = json.loads(response.read().decode("utf-8"))
                if not DataJudBatchService._resposta_incompleta(resultado):
                    return resultado
                # Sobrecarregado, o DataJud responde 200 sem ter olhado tudo: o processo
                # pareceria não existir. Tenta de novo em vez de aceitar o vazio.
                last_error = TimeoutError("resposta incompleta do DataJud")
                logger.warning("DataJud: resposta incompleta (tentativa %s)", attempt)
                if attempt < DataJudBatchService.MAX_RETRIES:
                    time.sleep(attempt * 1.5)
            except urllib.error.HTTPError as exc:
                error_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
                if exc.code == 401 and not renovou:
                    # O CNJ troca a chave pública sem aviso: tenta uma vez com a que está publicada.
                    renovou = True
                    nova = datajud_chave.renovar(api_key)
                    if nova:
                        api_key = nova
                        attempt -= 1
                        continue
                retryable = exc.code in {429, 502, 503, 504}
                if retryable and attempt < DataJudBatchService.MAX_RETRIES:
                    time.sleep(attempt * 1.5)
                    last_error = exc
                    continue
                logger.warning("DataJud respondeu %s: %s", exc.code, error_body[:500])
                raise RuntimeError(f"Erro DataJud: HTTP {exc.code}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt < DataJudBatchService.MAX_RETRIES:
                    time.sleep(attempt * 1.5)
                    continue
                reason = getattr(exc, "reason", exc)
                raise RuntimeError(f"Timeout ao consultar DataJud: {reason}") from exc
            except json.JSONDecodeError as exc:
                raise RuntimeError("Resposta inválida do DataJud") from exc

        raise RuntimeError(f"Timeout ao consultar DataJud: {last_error}")

    @staticmethod
    def _resposta_incompleta(resultado: Dict[str, Any]) -> bool:
        """Busca vazia em que parte do índice falhou ou estourou o tempo."""
        if (resultado.get("hits") or {}).get("hits"):
            return False
        falhas = (resultado.get("_shards") or {}).get("failed") or 0
        return bool(resultado.get("timed_out")) or falhas > 0

    @staticmethod
    def _extract_total(response_data: Dict[str, Any]) -> int:
        total = response_data.get("hits", {}).get("total", 0)
        if isinstance(total, dict):
            return int(total.get("value", 0))
        if isinstance(total, int):
            return total
        return 0

    @staticmethod
    def _process_hits(
        filtros: BatchFiltroRequest,
        hits: Iterable[Dict[str, Any]]
    ) -> Tuple[List[ProcessoBatchResult], List[JurimetriaDataset]]:
        resultados: List[ProcessoBatchResult] = []
        dataset_rows: List[JurimetriaDataset] = []

        for hit in hits:
            source = hit.get("_source", {}) or {}

            numero_processo = (
                source.get("numeroProcesso")
                or source.get("numero_processo")
                or source.get("numeroProcessoCNJ")
            )

            data_ajuizamento = DataJudBatchService._parse_date(source.get("dataAjuizamento"))
            if not numero_processo or not data_ajuizamento:
                continue

            classe_processual = DataJudBatchService._extract_text_or_code(
                source.get("classe") or source.get("classeProcessual")
            )
            assunto_codigo = DataJudBatchService._extract_assunto_codigo(source.get("assuntos") or source.get("assunto"))

            resultados.append(
                ProcessoBatchResult(
                    numero_processo=str(numero_processo),
                    data_ajuizamento=data_ajuizamento,
                )
            )

            dataset_rows.append(
                JurimetriaDataset(
                    tribunal=filtros.tribunal_alias,
                    numero_processo=str(numero_processo),
                    data_ajuizamento=data_ajuizamento,
                    classe_processual=classe_processual or filtros.classe_processual,
                    assunto_codigo=assunto_codigo or filtros.assunto_codigo
                )
            )

        return resultados, dataset_rows

    @staticmethod
    def _persist_page(db: Session, filtros: BatchFiltroRequest, dataset_rows: List[JurimetriaDataset]) -> None:
        if not dataset_rows:
            return

        numeros = [row.numero_processo for row in dataset_rows]
        existing = db.query(JurimetriaDataset.numero_processo).filter(
            JurimetriaDataset.tribunal == filtros.tribunal_alias,
            JurimetriaDataset.numero_processo.in_(numeros)
        ).all()
        existing_numbers = {item[0] for item in existing}

        rows_to_insert = [row for row in dataset_rows if row.numero_processo not in existing_numbers]
        if not rows_to_insert:
            return

        try:
            db.add_all(rows_to_insert)
            db.commit()
        except Exception as exc:
            db.rollback()
            raise RuntimeError("Erro ao persistir dados de jurimetria") from exc

    @staticmethod
    def _parse_date(value: Optional[Any]) -> Optional[date]:
        """Aceita ISO e o formato compacto do DataJud (20141024113224)."""
        return ler_data(value)

    @staticmethod
    def _extract_text_or_code(value: Any) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            return str(value.get("codigo") or value.get("nome") or "") or None
        return str(value) if value else None

    @staticmethod
    def _extract_assunto_codigo(value: Any) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, list) and value:
            first = value[0]
            if isinstance(first, dict):
                return str(first.get("codigo") or "") or None
            if isinstance(first, str):
                return first
        if isinstance(value, dict):
            return str(value.get("codigo") or "") or None
        if isinstance(value, str):
            return value
        return None
