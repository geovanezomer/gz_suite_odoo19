#!/usr/bin/env bash
# =====================================================================
# Conferência OPCIONAL da auditoria de 29/08/2026.
#
# A versão anterior deste arquivo listava seis perguntas que "só o
# contêiner responde", e cada uma travava uma correção. Isso estava
# errado como desenho: pergunta que depende de alguém lembrar de
# perguntar é pendência disfarçada de procedimento.
#
# As seis foram FECHADAS EM CÓDIGO:
#
#   I1  rotas do portal      -> lidas da classe base em tempo de import
#                               (`gz_portal/controllers/portal.py`) e
#                               conferidas por teste
#   I2  rota de aceite       -> moot: a trilha na assinatura nativa foi
#                               APOSENTADA (decisão D3)
#   I3  tabela de acesso     -> moot: o código usa `self._table`
#   I4  conta pendente       -> virou item de PRONTIDÃO no painel de
#                               fluxo projetado, visível a quem opera
#   I5  título sem vencimento-> já era um bloco de prontidão do painel
#   I6  campos de getattr    -> virou teste que roda DENTRO do Odoo
#                               (`gz_addons/tests/test_padroes.py`)
#   EXTRA _reverse_moves     -> virou teste de assinatura
#
# O que sobra aqui é conferência, não pendência: roda em segundos e
# mostra o estado da base. Ninguém precisa rodar para nada funcionar.
#
# USO:
#   bash conferencia-auditoria.sh convsul_odoo convsul_db gzcon
#
# SÓ LEITURA. Pode rodar em produção.
# =====================================================================
set -u

APP="${1:-convsul_odoo}"
DB_CONTAINER="${2:-convsul_db}"
DB="${3:-gzcon}"

echo "===================================================================="
echo " Conferência da auditoria — $(date '+%Y-%m-%d %H:%M')"
echo " app=$APP  banco=$DB_CONTAINER/$DB"
echo "===================================================================="

t() { echo; echo "--------------------------------------------------------------------"; echo "$1"; echo "--------------------------------------------------------------------"; }

t "1 · Versões instaladas x versões do pacote

Se alguma vier menor que o esperado, a atualização não pegou naquele
módulo — e as migrações dele não rodaram."
docker exec "$DB_CONTAINER" psql -U odoo -d "$DB" -c \
  "SELECT name, latest_version, state
     FROM ir_module_module
    WHERE name IN ('gz_mcp','gz_clinica','gz_sign','gz_financeiro_br',
                   'whatsapp_mkt','payment_asaas_novo','gz_portal',
                   'gz_clinica_comissao','gz_clinica_whatsapp')
    ORDER BY name;" 2>/dev/null || echo "  !! psql falhou"

t "2 · O segredo do webhook do WhatsApp foi gerado?

A rota deixou de aceitar requisição sem token. Se o parâmetro estiver
vazio, TODA mensagem recebida volta 403 — em silêncio."
docker exec "$DB_CONTAINER" psql -U odoo -d "$DB" -c \
  "SELECT key, CASE WHEN COALESCE(value,'') = '' THEN 'VAZIO -- RECUSA TUDO'
                    ELSE 'configurado' END AS situacao
     FROM ir_config_parameter WHERE key = 'wl.webhook_secret';" 2>/dev/null \
  || echo "  !! psql falhou"

t "3 · Alçada: alguém ficou sem teto?

Zero no usuário significa SEM LIMITE; o padrão da empresa cobre isso.
Se ambos forem zero, aquele usuário movimenta qualquer valor."
docker exec "$DB_CONTAINER" psql -U odoo -d "$DB" -c \
  "SELECT c.name AS empresa,
          COALESCE(c.gz_alcada_padrao, 0) AS padrao_empresa,
          COUNT(u.id) FILTER (
              WHERE COALESCE(u.gz_alcada_maxima, 0) = 0) AS usuarios_sem_teto
     FROM res_company c LEFT JOIN res_users u ON u.company_id = c.id
    GROUP BY c.name, c.gz_alcada_padrao;" 2>/dev/null \
  || echo "  (campo ainda não existe — módulo não atualizado)"

t "4 · Canais de bot ativos SEM allowlist

Canal ativo e sem ninguém autorizado recusa tudo — fail-closed de
propósito. Aparece aqui para não ser confundido com defeito."
docker exec "$DB_CONTAINER" psql -U odoo -d "$DB" -c \
  "SELECT ch.name, ch.platform, ch.status,
          COUNT(u.id) AS autorizados
     FROM ai_bot_channel ch
     LEFT JOIN ai_bot_channel_user u
            ON u.channel_id = ch.id AND u.active
    GROUP BY ch.id, ch.name, ch.platform, ch.status;" 2>/dev/null \
  || echo "  (sem canais, ou módulo não atualizado)"

t "5 · Contas de encargos configuradas?

Sem elas, juros e tarifa caem na conta genérica e não se separam.
Não impede operar — o retorno da ferramenta avisa."
docker exec "$DB_CONTAINER" psql -U odoo -d "$DB" -c \
  "SELECT key, value FROM ir_config_parameter
    WHERE key LIKE 'gz_mcp.conta_%' ORDER BY key;" 2>/dev/null \
  || echo "  !! psql falhou"

t "6 · As marcas de IGNORADA nas NF-e sobreviveram?

Ver a migração 19.0.33.0.0: se vier zero ignoradas e muitas pendentes,
vale perguntar à operação se alguém lembra de ter ignorado notas."
docker exec "$DB_CONTAINER" psql -U odoo -d "$DB" -c \
  "SELECT COUNT(*) FILTER (WHERE gz_ignorada) AS ignoradas,
          COUNT(*) FILTER (WHERE NOT COALESCE(gz_ignorada,FALSE)
                             AND move_id IS NULL) AS pendentes,
          COUNT(*) AS total
     FROM gz_nfe_recebida;" 2>/dev/null \
  || echo "  (tabela ausente — módulo não instalado)"

echo
echo "===================================================================="
echo " Fim. Nada aqui bloqueia operação — é conferência."
echo "===================================================================="
