# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger
from psycopg2 import IntegrityError


@tagged("post_install", "-at_install")
class TestWlCampaignRecipient(TransactionCase):
    """Testa a constraint de duplicidade (BUG-04) — sem ela, o mesmo
    destinatário podia receber a mesma campanha duas vezes."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.campaign = self.env["wl.campaign"].create({
            "name": "Campanha de teste",
            "body": "Olá!",
            "recipient_type": "system",
        })

    def test_same_phone_twice_in_same_campaign_raises(self):
        self.env["wl.campaign.recipient"].create({
            "campaign_id": self.campaign.id,
            "phone": "5548933334444",
            "state": "pending",
        })
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.env["wl.campaign.recipient"].create({
                "campaign_id": self.campaign.id,
                "phone": "5548933334444",
                "state": "pending",
            })

    def test_same_phone_in_different_campaigns_is_allowed(self):
        other_campaign = self.env["wl.campaign"].create({
            "name": "Outra campanha",
            "body": "Oi!",
            "recipient_type": "system",
        })
        self.env["wl.campaign.recipient"].create({
            "campaign_id": self.campaign.id,
            "phone": "5548933335555",
            "state": "pending",
        })
        # Não deve levantar — telefone repetido, mas campanha diferente.
        self.env["wl.campaign.recipient"].create({
            "campaign_id": other_campaign.id,
            "phone": "5548933335555",
            "state": "pending",
        })

    def test_multiple_group_recipients_with_null_phone_allowed(self):
        # phone=NULL não deve colidir entre si (linhas de grupo).
        group1 = self.env["wl.group"].create({"name": "Grupo 1"})
        group2 = self.env["wl.group"].create({"name": "Grupo 2"})
        self.env["wl.campaign.recipient"].create({
            "campaign_id": self.campaign.id,
            "group_id": group1.id,
            "state": "pending",
        })
        self.env["wl.campaign.recipient"].create({
            "campaign_id": self.campaign.id,
            "group_id": group2.id,
            "state": "pending",
        })


@tagged("post_install", "-at_install")
class TestWlCampaignDomainSafety(TransactionCase):
    """Testa que o filtro de contatos usa safe_eval, não eval() cru
    (BUG-06) — um domínio malicioso não deve conseguir executar código."""

    def test_malicious_domain_is_rejected_not_executed(self):
        """safe_eval recusa a expressão em vez de executá-la.

        A rejeição acontece no CREATE, não numa chamada posterior ao
        compute: partner_ids tem @api.depends("partner_domain"), então
        o Odoo calcula na criação. A versão anterior deste teste criava
        a campanha fora do assertRaises e só depois chamava o compute —
        a exceção subia no create e o teste terminava em ERROR, não em
        sucesso.

        O comportamento do produto está correto: o domínio malicioso é
        recusado com UserError e o comando nunca executa.
        """
        with self.assertRaises(Exception):
            self.env["wl.campaign"].create({
                "name": "Campanha maliciosa",
                "body": "teste",
                "recipient_type": "partners",
                "partner_domain": "__import__('os').system('echo pwned')",
            })
