# Proxy do DJEN

O DJEN (CNJ) só atende acessos do Brasil. A API do Nomos roda num servidor fora
do país, então as consultas ao DJEN passam por um proxy num servidor brasileiro.
Só essas consultas usam o proxy; o resto da API sai direto.

1. Contrate um VPS pequeno com Ubuntu num datacenter **no Brasil** (São Paulo).
   1 vCPU e 1 GB de RAM sobram.
2. No servidor novo, como root:

   ```bash
   # copie deploy/djen-proxy/instalar.sh para o servidor (scp, ou cole num arquivo)
   bash instalar.sh 179.236.74.1
   ```

   O script instala o tinyproxy, libera só o IP da API, cria a senha, testa o
   DJEN e imprime a linha `DJEN_PROXY_URL=...`.
3. No Dokploy, em nomos-api (prod e dev), cole essa linha em Environment e faça
   o deploy. A busca automática roda 90 s depois que a API sobe.

Para trocar a senha, apague `/etc/tinyproxy/djen.senha` e rode o script de novo.
