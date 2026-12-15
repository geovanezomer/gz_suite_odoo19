# -*- coding: utf-8 -*-
"""Split de pagamento: cadastro, validação e contabilização.

O split é funcionalidade EXCLUSIVA da API do Asaas — não existe pela
interface web. Sem código, não há split nenhum, e o módulo tinha zero
ocorrências da palavra.

As duas propriedades que estes testes fixam:

1. **Só contabiliza depois de liquidado.** Split configurado pode ser
   recusado ou cancelado pelo Asaas; registrar antes cria uma obrigação
   que pode não existir.
2. **Carteira sem destino não passa.** Split registrado e não
   contabilizado é pior que não registrado — parece tratado.
"""
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "asaas_split")
class TestSplit(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Carteira = cls.env["asaas.carteira"]
        cls.Split = cls.env["asaas.split"]
        cls.parceiro = cls.env["res.partner"].create({"name": "Prestador X"})

    def _carteira(self, **extra):
        vals = {
            "name": "Prestador X",
            "wallet_id": "0021c712-d963-4d86-a59d-031e7ac51a2e",
            "tipo": "externa",
            "partner_id": self.parceiro.id,
        }
        vals.update(extra)
        return self.Carteira.create(vals)

    # ── Cadastro da carteira ──────────────────────────────────────────

    def test_carteira_externa_exige_parceiro(self):
        with self.assertRaises(UserError) as ctx:
            self._carteira(partner_id=False)
        self.assertIn("parceiro", str(ctx.exception).lower())

    def test_carteira_interna_exige_empresa_destino(self):
        """Sem o destino, o repasse fica sem contrapartida."""
        with self.assertRaises(UserError) as ctx:
            self._carteira(tipo="interna", partner_id=False,
                           empresa_destino_id=False)
        self.assertIn("empresa destino", str(ctx.exception).lower())

    def test_wallet_id_e_unico_por_empresa(self):
        self._carteira()
        with self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self._carteira(name="Duplicada")

    # ── Contabilização ────────────────────────────────────────────────

    def test_nao_contabiliza_split_pendente(self):
        """A propriedade central.

        Split configurado pode ser recusado (`REFUSED`) ou cancelado por
        expiração do bloqueio. Contabilizar antes registra um repasse
        que o Asaas ainda pode não fazer.
        """
        split = self.Split.create({
            "charge_id": "pay_001",
            "carteira_id": self._carteira().id,
            "percentual": 20.0,
        })
        with self.assertRaises(UserError) as ctx:
            split.gz_contabilizar()
        self.assertIn("não liquidado", str(ctx.exception))

    def test_nao_contabiliza_sem_valor_liquidado(self):
        """O valor que importa é o que o Asaas informou ter repassado,
        não o configurado — os dois divergem quando o líquido muda."""
        split = self.Split.create({
            "charge_id": "pay_002",
            "carteira_id": self._carteira().id,
            "percentual": 20.0,
        })
        split.sudo().write({"estado": "DONE"})
        with self.assertRaises(UserError) as ctx:
            split.gz_contabilizar()
        self.assertIn("valor liquidado", str(ctx.exception))

    def test_carteira_sem_conta_contabil_e_recusada(self):
        """Registrado e não contabilizado parece tratado, e não está."""
        split = self.Split.create({
            "charge_id": "pay_003",
            "carteira_id": self._carteira().id,
            "percentual": 20.0,
        })
        split.sudo().write({"estado": "DONE", "valor_liquidado": 19.60})
        with self.assertRaises(UserError) as ctx:
            split.gz_contabilizar()
        self.assertIn("conta contábil", str(ctx.exception))

    # ── Eventos ───────────────────────────────────────────────────────

    def test_evento_de_split_desconhecido_nao_quebra(self):
        self.assertFalse(
            self.Split.gz_registrar_evento("split_inexistente",
                                           {"status": "DONE"}))

    def test_evento_atualiza_estado_e_valor(self):
        split = self.Split.create({
            "charge_id": "pay_004",
            "split_id": "spl_004",
            "carteira_id": self._carteira().id,
            "percentual": 20.0,
        })
        self.Split.gz_registrar_evento(
            "spl_004", {"status": "REFUSED",
                        "refusalReason": "RECEIVABLE_UNIT_AFFECTED"})
        self.assertEqual(split.estado, "REFUSED")
        self.assertIn("RECEIVABLE", split.motivo_recusa)

    def test_falha_ao_contabilizar_nao_derruba_o_evento(self):
        """Mesma lição do `_asaas_finalize_linked_payment`: não derruba,
        mas também não fica em silêncio."""
        split = self.Split.create({
            "charge_id": "pay_005",
            "split_id": "spl_005",
            "carteira_id": self._carteira().id,  # sem conta contábil
            "percentual": 20.0,
        })
        # Não levanta, apesar de a contabilização ser impossível.
        self.Split.gz_registrar_evento(
            "spl_005", {"status": "DONE", "totalValue": 19.60})
        self.assertEqual(split.estado, "DONE")
        self.assertFalse(split.move_id)
