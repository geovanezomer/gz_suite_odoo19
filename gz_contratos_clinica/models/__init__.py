from . import contrato_clinica
from . import termos
# Fundação a0 (15/10/2026): página dos termos assinados por token — AD1P.
from . import termo_link
# FE3 (19/10/2026, E2-2): a "Filial que atende" do convênio só muda pelo gestor da clínica.
from . import convenio_filial
# FM1 (21/10/2026, 2110a): cláusula de aceite eletrônico nos termos de adesão e de inclusão.
from . import clausula_aceite
# FR3 (22/10/2026, D-R4): o termo ADITIVO de dados (Editar contrato da Gestão de Contratos).
from . import aditivo
# FR7 (24/10/2026): o arquivo diário dos termos assinados por e-mail.
from . import arquivo_email
# Obra 0811 (N2a): a troca do contato do titular nos termos e nas assinaturas, o alto impacto e a
# espera de 7 dias (`_gz_sign_bloqueio`). DEPOIS de `aditivo` (lê `gz_aditivo_dados`).
from . import contato_ponte
# O5A (obra 2011, onda 5): o "Desfazer cancelamento" cancela o termo de cancelamento não assinado.
from . import termos_desfazer
# Obra 2011, onda 3, O3B (25/11/2026): que termo cada ato da alteração do contrato pede
# (`TERMO_DO_ATO`; o gancho `_gz_termos_dos_atos` do núcleo).
from . import ato_termo
# S9 (obra ARQ F3): a cláusula da multa própria do dependente, pela versão do termo.
from . import multa_dependente
# E3 do motor de família (obra ARQ F3, etapa 2): o efeito do termo assinado passa pelo motor.
from . import motor_termo
