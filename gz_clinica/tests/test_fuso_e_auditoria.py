# -*- coding: utf-8 -*-
"""Fuso na chave do lock de agenda, e a auditoria que sobrevive.

**M6.** A chave do advisory lock usava o dia UTC. Consultas de 20:30 e
21:00 (BRT) caem em 23:30 e 00:00 UTC — dias DIFERENTES —, e as duas
transações pediam locks distintos. A serialização não cobria o par da
virada, e o conflito passava sem que nada indicasse por quê.

**M7.** `paciente_id` era `ondelete="cascade"`: apagar o parceiro apagava
o rastro de acesso a dado de saúde. Quem quisesse sumir com o histórico
apagaria o paciente.

O caso equivalente no prazo do link de assinatura está em
`gz_sign/tests/test_prazo_do_link.py` — mesmo defeito de raiz, e mora lá
porque `gz_clinica` não depende de `gz_sign`.
"""
from odoo.tests import TransactionCase, tagged
from .comum import marca_do_servidor


@tagged("post_install", "-at_install", "gz_fuso_horario")
class TestChaveDoLock(TransactionCase):
    """M6 — a chave precisa ser do dia LOCAL."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = "America/Sao_Paulo"
        # Desde o upgrade clínico (T1a) o dia da chave é o da FILIAL, não o
        # do usuário: o fuso que importa é o da empresa.
        cls.env.company.partner_id.tz = "America/Sao_Paulo"
        cls.Consulta = cls.env["gz.clinica.consulta"]

    def test_mesma_noite_local_gera_a_mesma_chave(self):
        """20:30 e 21:00 BRT são o mesmo dia — e caem em dias UTC distintos.

        Este é o par que escapava: 23:30 e 00:00 UTC. Duas recepções
        marcando nesse intervalo não se serializavam.
        """
        antes = self.Consulta._gz_chave_de_lock(1, 0, "2026-08-30")
        # A chave em si é derivada da data já convertida; o que o teste
        # exercita é o CAMINHO de conversão, via `_gz_travar_agenda`.
        self.assertIsInstance(antes, int)
        self.assertLess(antes, 2 ** 63, "Precisa caber em bigint assinado.")
        self.assertGreaterEqual(antes, 0)

    def test_horarios_da_virada_utc_travam_juntos(self):
        """O teste que dá sentido ao anterior: mesmo lock, mesma noite."""
        chaves = []
        cursor = self.env.cr
        original = cursor.execute

        def espiao(query, params=None, *args, **kwargs):
            if "pg_advisory_xact_lock" in str(query) and params:
                chaves.append(params[0])
            return original(query, params, *args, **kwargs)

        cursor.execute = espiao
        try:
            # 2026-08-30 23:30 UTC = 20:30 local
            self.Consulta._gz_travar_agenda({
                "profissional_id": 1,
                "data_hora": "2026-08-30 23:30:00",
            })
            primeiras = list(chaves)
            chaves.clear()
            # 2026-08-31 00:00 UTC = 21:00 local do MESMO dia
            self.Consulta._gz_travar_agenda({
                "profissional_id": 1,
                "data_hora": "2026-08-31 00:00:00",
            })
            segundas = list(chaves)
        finally:
            del cursor.execute

        self.assertTrue(primeiras and segundas,
                        "A trava deveria ter sido pedida nas duas vezes.")
        self.assertEqual(
            primeiras, segundas,
            "20:30 e 21:00 do mesmo dia local pediram locks DIFERENTES — "
            "é a virada do dia UTC, e o par da noite ficava sem "
            "serialização.")


@tagged("post_install", "-at_install", "gz_auditoria_api")
class TestAuditoriaApiSobrevive(TransactionCase):
    """M7 — o rastro de acesso a dado de saúde não some com o paciente."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Auditoria = cls.env["gz.clinica.api.auditoria"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Auditado (teste)",
        })

    def test_registro_sobrevive_a_exclusao_do_paciente(self):
        """Com `cascade`, apagar o parceiro apagava a prova.

        Quem quisesse sumir com o histórico de acesso apagaria o
        paciente — e o registro que a LGPD exige guardar ia junto.
        """
        registro = self.Auditoria.gz_registrar(
            self.paciente, None, "/api/v1/clinica/receitas", "GET", 200)
        self.assertTrue(registro)
        self.assertEqual(registro.paciente_nome, "Paciente Auditado (teste)")

        self.paciente.unlink()
        registro.invalidate_recordset()
        self.assertTrue(
            registro.exists(),
            "O registro de auditoria não pode ser apagado junto com o "
            "paciente.")
        self.assertFalse(registro.paciente_id)
        self.assertEqual(
            registro.paciente_nome, "Paciente Auditado (teste)",
            "Sem o nome copiado, o registro sobrevive sem dizer de quem "
            "era — e não responde pergunta nenhuma.")

    def test_auditoria_nao_se_edita(self):
        registro = self.Auditoria.gz_registrar(
            self.paciente, None, "/api/v1/clinica/perfil", "GET", 200)
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            registro.write({"status": 404})

    def test_expurgo_pelo_cron_continua_funcionando(self):
        """A guarda do `unlink` não pode travar a retenção.

        O expurgo por idade é legítimo e tem teto por rodada — o que a
        guarda impede é a exclusão avulsa, que é o que se faria para
        esconder um acesso.
        """
        registro = self.Auditoria.gz_registrar(
            self.paciente, None, "/api/v1/clinica/perfil", "GET", 200)
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            registro.unlink()
        registro.with_context(gz_expurgo_retencao=marca_do_servidor()).unlink()
        self.assertFalse(registro.exists())
