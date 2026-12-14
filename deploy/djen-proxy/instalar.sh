#!/usr/bin/env bash
# Proxy do DJEN: roda num servidor no Brasil (Ubuntu/Debian) e deixa a API do
# Nomos, hospedada fora do país, consultar o DJEN do CNJ, que bloqueia acessos
# de outros países.
#
# Uso (como root):  bash instalar.sh <IP do servidor da API>
# Ex.:              bash instalar.sh 179.236.74.1
#
# O proxy só aceita conexões do IP informado, com usuário e senha, e só abre
# caminho para comunicaapi.pje.jus.br. No fim, mostra o DJEN_PROXY_URL que vai
# nas variáveis de ambiente do nomos-api.
set -euo pipefail

IP_API="${1:?Informe o IP do servidor da API do Nomos}"
PORTA=8888
USUARIO=nomos
CONF=/etc/tinyproxy/tinyproxy.conf
FILTRO=/etc/tinyproxy/djen.filtro

apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq tinyproxy curl openssl >/dev/null

if [ -f /etc/tinyproxy/djen.senha ]; then
  SENHA="$(cat /etc/tinyproxy/djen.senha)"
else
  SENHA="$(openssl rand -hex 24)"
  (umask 077; printf '%s' "$SENHA" > /etc/tinyproxy/djen.senha)
fi

printf '%s\n' '^comunicaapi\.pje\.jus\.br$' > "$FILTRO"

cat > "$CONF" <<CONFIG
User tinyproxy
Group tinyproxy
Port $PORTA
Listen 0.0.0.0
Timeout 60
MaxClients 20
LogLevel Warning
Syslog On
DisableViaHeader Yes
Allow 127.0.0.1
Allow $IP_API
BasicAuth $USUARIO $SENHA
ConnectPort 443
Filter "$FILTRO"
FilterURLs Off
FilterDefaultDeny Yes
CONFIG
chown root:tinyproxy "$CONF" && chmod 640 "$CONF"

systemctl enable --now tinyproxy >/dev/null
systemctl restart tinyproxy

if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  ufw allow from "$IP_API" to any port "$PORTA" proto tcp >/dev/null
fi

sleep 1
CODIGO="$(curl -s -o /dev/null -w '%{http_code}' -m 30 \
  -x "http://$USUARIO:$SENHA@127.0.0.1:$PORTA" \
  'https://comunicaapi.pje.jus.br/api/v1/comunicacao?numeroProcesso=10161246520238260477&pagina=1&itensPorPagina=1' || true)"

IP_PUBLICO="$(curl -s -m 10 https://api.ipify.org || echo SEU_IP)"
echo
if [ "$CODIGO" = "200" ]; then
  echo "OK: o DJEN respondeu 200 por este servidor."
else
  echo "ATENÇÃO: o DJEN respondeu $CODIGO por este servidor (esperado 200)."
fi
echo
echo "Coloque esta variável no nomos-api (Dokploy > Environment) e faça o deploy:"
echo "DJEN_PROXY_URL=http://$USUARIO:$SENHA@$IP_PUBLICO:$PORTA"
