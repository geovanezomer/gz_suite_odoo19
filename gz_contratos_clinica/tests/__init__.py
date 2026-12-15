from . import test_termos
from . import test_efeito_related
from . import test_termos_publico
# AC3 (onda a4, 16/10/2026): varredura de RPC com `sudo`.
from . import test_rpc_privado
# PAR1 (entrega 1710a, 17/10/2026): as abas da página dos termos (assinados / parados).
from . import test_pagina_abas
# PAR2 (entrega 1710b, 17/10/2026): link com várias unidades e o seletor "Unidade" da página.
from . import test_pagina_multiunidade
# Onda c1 (FC4, 17/10/2026): página dos termos (parados antigos, convite, fixo, entradas forjadas, IP, aviso de vencimento).
from . import test_c1_pagina
# FD1 (entrega 1710d, 17/10/2026): a faixa do gargalo e o painel "Notas e histórico" da aba dos parados.
from . import test_d1_notas
# FE2 (entrega 1910a, 19/10/2026): o aceite antigo do vínculo nasce na empresa do convênio (E1-2).
from . import test_e2_aceite_empresa
# FE3 (entrega 1910a, 19/10/2026): pedido forjado no vínculo (E2-1), "Filial que atende" (E2-2), envio_erro (E2-4).
from . import test_e3_filial_e_origem
# FE3b (entrega 1910a, 19/10/2026): pedido, convênio e envio_erro conferidos depois de criados (E3-1).
from . import test_e3b_defaults
# FF1 (entrega 1910b, 19/10/2026): o Anexo I imprime o nome da mãe e o do pai de cada dependente.
from . import test_f1_anexo
# FG1 (entrega 1910b, 19/10/2026): WhatsApp e Notas na aba "Contratos assinados" (o lado da página).
from . import test_g1_assinados
# FF3 (entrega 1910b, 19/10/2026): as marcas que calam o termo automático só valem no servidor (F2-M1).
from . import test_ff3_marcas_termos
# FF3B (entrega 1910b, 19/10/2026): a importação do administrador do sistema não manda termos (`import_file`).
from . import test_ff3b_importacao_termos
# FF3C (entrega 1910b, 19/10/2026): as marcas que calam o termo são a sentinela do servidor; `install_mode` só
# do usuário do sistema, `import_file` só do administrador — também nos botões que elevam a `sudo`.
from . import test_ff3c_marcas_termos
# FH1 (20/10/2026, pacote 2010a): as marcas do link dos termos assinados (`gz_termo_link_interno`) e do
# expurgo do registro de acesso (`gz_expurgo_retencao`) são a sentinela do servidor.
from . import test_fh1_marcas_termo_link
# FM1 (21/10/2026, pacote 2110a): cláusula de aceite eletrônico nos termos de adesão e de inclusão.
from . import test_m1_clausula_aceite
# FR3 (22/10/2026, D-R4): o termo aditivo de dados.
from . import test_fr3_aditivo_termo
# FR4 (22/10/2026, F5/A4): o termo aditivo de troca de UC.
from . import test_fr4_troca_uc_termo
# FW1 (22/10/2026): o -u não religa as rotinas dos termos.
from . import test_fw1_crons
# FR7 (24/10/2026): o arquivo diário dos termos assinados por e-mail.
from . import test_fr7_arquivo_email
# FR9 (24/10/2026): o termo assinado em papel — aceite, página dos termos e arquivo diário.
from . import test_fr9_papel
# Obra 0811 (N2a): a troca do contato do titular nos termos e a espera de 7 dias.
from . import test_contato_ponte
from . import test_1911_arquivo_pdf
# Tarefa E da onda 1 (C12 / BUG-06): termo de inclusão assinado com o titular falecido.
from . import test_o1e_falecimento_termo
# Obra 2011, onda 2, O2A (24/11/2026): o cancelamento encerra o aditivo aberto da família (C7).
from . import test_o2a_termos_abertos
# O2C (onda 2): os termos de "Mudar de titular" (P2/S8) e da saída do dependente que vira titular (D4a).
from . import test_o2c_termos
# O5A (onda 5): o "Desfazer cancelamento" cancela o termo de cancelamento ainda não assinado.
from . import test_o5a_termo_cancelamento
# Obra 2011, onda 3, O3B (25/11/2026): a tabela ato→termo (cada ato → termo; desconhecido → erro).
from . import test_o3_ato_termo
# O5B (onda 5): os termos da troca para outra cooperativa (adesão assinada antes, sem reabrir os 7 dias).
from . import test_o5b_termos
# Obra 2811, frente C: a tarefa do termo (vencida, efeito pendente) na caixa do gestor.
from . import test_2811_s_c
# Obra 2811, frente D2: o termo com taxa zero e a data da chave D4(a).
from . import test_2811_s_d2
# Obra 0512 (Q46): a tarefa do termo pela regra única da unidade do vínculo.
from . import test_0512_responsavel
# Obra 0512 (integração): o termo nasce sem a idade máxima do plano (Q48, P0).
from . import test_0512_integ
# Obra ARQ, F2 (15/12/2026): a fábrica única dos dados de teste do termo (`fabrica.py`).
from . import test_f2_fabrica
from . import test_f3_e3_ponte
from . import test_f3_c2_termos
# Obra ARQ F3, etapa 3b (C3): a multa no termo de exclusão (REAUD-1) e o ciclo da S9 (Q-A)
from . import test_f3_c3_termos
# Obra ARQ F3, etapa 3c: decisões 6 (multa do dia do pedido) e 7 (isenção no backend) do dono
from . import test_f3_c3c_termos
