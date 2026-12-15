from . import adesao
from . import convenio_area
from . import empresa
from . import convite
from . import whatsapp_mkt
from . import funil
from . import cadastro
from . import crm_funil
from . import assistentes
from . import aviso_assinatura
from . import edicao
# Upgrade do autoatendimento (fundação a0, 15/10/2026): depois de `edicao`, porque estendem o
# que ele define. conferencia (aprovar/encerrar, secretária — AD2G), termo_hooks (ganchos no
# gz.contrato — AD2E), mensagens (fila e textos por unidade — AD1M), rotinas (lembretes e
# resumo diário — AD2R), tela_final (telas do fim — AD2W).
from . import conferencia
from . import termo_hooks
from . import mensagens
from . import rotinas
from . import tela_final
# Onda a4 (AC5, 16/10/2026): quem é "da unidade" para a regra de contatos e vínculos da secretária.
from . import partner_conferencia
# PAR1 (entrega 1710a, 17/10/2026): a aba "Contratos parados" da página dos termos (ganchos de
# gz.termo.link) e a mensagem do WhatsApp por unidade. Depois de edicao e mensagens.
from . import pagina_parados
# FD1 (entrega 1710d, 17/10/2026): a aba dos parados como extensão do CRM — os leads antes da
# assinatura, o painel "Notas e histórico" e a anotação pela página. Depois de pagina_parados.
from . import pagina_parados_crm
# FG1 (entrega 1910b, 19/10/2026): WhatsApp e Notas na aba "Contratos assinados" da página dos termos
# (ganchos de gz.termo.link) e a mensagem do WhatsApp dos assinados por unidade. Depois de
# pagina_parados_crm (reaproveita o painel, a higiene e o número).
from . import pagina_assinados
# FK3 (20/10/2026, pacote 2010c): os botões "Capturar" do pedido pelo balcão — a câmera guiada do
# gz_clinica grava pelo método do servidor que confere unidade, papel, pedido, campo e arquivo.
# Depois de cadastro e conferencia (usa as fotos, a validação e os grupos da equipe).
from . import captura_balcao
# FM2 (21/10/2026, pacote 2110a): o funil curto — cartão de preço e "Pedir selfie" por unidade, a
# sessão da assinatura (um código só), assinar pela API do gz_sign, fotos depois, a medição do
# funil. Por último: estende o que os arquivos acima definem.
from . import funil_curto
# FW2 (22/10/2026): o código pelos dois canais (e-mail na hora + WhatsApp com disjuntor), os tetos
# por CPF, conexão e e-mail, o registro dos envios e o "celular não confirmado". Depois de tudo:
# substitui `_gz_disparar_codigo` (adesao.py) e estende o `_cron_expirar`.
from . import codigo_canais
# FR9 (24/10/2026): o pedido com o termo assinado em papel (offline) — nada à pessoa, o termo só como
# documento para imprimir. Por último: estende `_gz_avisar` (a porta das mensagens à pessoa).
from . import termo_papel
# 2611 (03/11/2026): o lead do SITE ligado ao pedido e o resultado (contrato, dependentes) no CRM.
# Por último: estende `_gz_crm_aplicar` (crm_funil) e lê `celular`/`t_email` (cadastro).
from . import crm_site
# Obra 0811 (lote N2b; revisão, 09/11/2026): a 2ª via de um termo — o link próprio da cópia
# (modelos novos, sem herança de outro arquivo daqui).
from . import copia_termo
# Obra 0811 (lote N2b, 08/11/2026): a troca de contato do associado — os ganchos do núcleo
# (gz_clinica/contato_troca), a revogação das credenciais do pedido, a prova do pedido e o "Número
# errado". Por último: estende o que os arquivos acima definem.
from . import contato_adesao
# Obra 0811 (lote R-FAM): os termos da família com o estado escrito (item 15), o registro para o
# gestor com protocolo (item 16a) e a lista "Fez 18 sem CPF" (item 16b). Por último: estendem o pedido,
# o vínculo e o termo como os arquivos acima os deixam.
from . import familia_termos
from . import registro_gestor
from . import lembretes_recepcao
