from . import test_contratos
from . import test_responsavel
# AC3 (onda a4, 16/10/2026): varredura de RPC com `sudo`.
from . import test_rpc_privado
# FE1 (19/10/2026, entrega 1910a): quem assina pela empresa é a empresa do contrato.
from . import test_e1_quem_assina
# FE2 (19/10/2026, entrega 1910a): contexto "interno" só no servidor (E1-3) e a tela (E1-M1).
from . import test_e2_interno
# FE3 (19/10/2026, entrega 1910a): o pedido avulso não mexe no contrato (E2-1); empresa de destino (E2-3).
from . import test_e3_origem
# FE3b (19/10/2026, entrega 1910a): o contrato criado é conferido, não só o vals (E3-1).
from . import test_e3b_defaults
# FR9 (24/10/2026): a assinatura em papel (offline) — o caminho interno do contrato.
from . import test_fr9_papel
# V5-PDF (10/11/2026): o termo em papel sai completo, com a imagem do papel no lugar da folha de assinatura.
from . import test_v5_papel_completo
