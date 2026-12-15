# -*- coding: utf-8 -*-
"""Exceções (pedido do dono, 09/11/2026): desfazer a saída feita por engano (o gestor também —
conselho V3, OPS-3) e reincluir sem a quarentena (só `base.group_system`), motivo obrigatório,
evento no histórico.

Vermelhos contra o código de antes (`763fb23`): os métodos, o tipo `exclusao_anulada` e o
assistente não existem; a quarentena e as trocas contavam toda exclusão.
Rodar: --test-tags /gz_clinica:TestVinculoExcecoes
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, marca_do_servidor


@tagged("post_install", "-at_install", "gz_excecoes")
class TestVinculoExcecoes(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Coop Exceções", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família exceções", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12, "dependentes_max": 3,
            "trocas_max": 1, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 180})
        cls.admin = new_test_user(cls.env, login="admin_excecoes",
                                  groups="base.group_user,base.group_system")
        cls.recepcao = new_test_user(cls.env, login="recep_excecoes",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="gestor_excecoes",
                                   groups="base.group_user,gz_clinica.group_gestor")

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular Exceções")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-EXC", "data_adesao": self.hoje - relativedelta(months=3)})
        self.ana = self._gz_paciente("Ana Exceções")
        self.adesao_ana = self.hoje - relativedelta(months=2)
        self.v_ana = self._dep(self.ana, self.adesao_ana)

    def _dep(self, pessoa, adesao=None):
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-EXC", "data_adesao": adesao or self.hoje})

    def _desligar(self, vinculo):
        vinculo.with_context(gz_motivo="desligado por engano").write({"ativo": False})
        return self.Evento.search([("vinculo_id", "=", vinculo.id), ("tipo", "=", "exclusao")],
                                  order="id desc", limit=1)

    def _eventos(self, vinculo, tipo):
        return self.Evento.search([("vinculo_id", "=", vinculo.id), ("tipo", "=", tipo)])

    # ── 1. Desfazer a saída ──────────────────────────────────────────────
    def test_admin_desfaz_a_saida_como_se_nao_tivesse_saido(self):
        saida = self._desligar(self.v_ana)
        inclusoes = len(self._eventos(self.v_ana, "inclusao"))
        assistente = self.env["gz.clinica.vinculo.excecao.wizard"].with_user(self.admin).create(
            {"vinculo_id": self.v_ana.id, "acao": "desfazer",
             "motivo": "Desligada por engano na lista da família."})
        self.assertEqual(assistente.data_saida, saida.data, "o assistente mostra a data da saída")
        assistente.action_confirmar()
        self.v_ana.invalidate_recordset()
        self.assertTrue(self.v_ana.ativo)
        self.assertEqual(self.v_ana.data_adesao, self.adesao_ana, "os prazos não recomeçam")
        self.assertEqual(len(self._eventos(self.v_ana, "inclusao")), inclusoes,
                         "não é uma reinclusão")
        [anulada] = self._eventos(self.v_ana, "exclusao_anulada")
        self.assertEqual(anulada.evento_anulado_id, saida)
        self.assertIn("desfeita por admin_excecoes", anulada.motivo)
        self.assertIn("Desligada por engano na lista da família.", anulada.motivo)
        self.assertEqual(saida.anulacao_ids, anulada)

    def test_desfazer_trava_a_familia_antes_de_contar(self):
        """A10 (levantamento de 11/11/2026): dois gestores desfazendo, ao mesmo tempo, a saída de
        dois dependentes da mesma família passavam os dois pela contagem do limite do plano. O
        "Desfazer" pega a MESMA trava por titular da inclusão (`pg_advisory_xact_lock(73011,
        titular)`) antes de contar. Vermelho contra 0020f21 (sem trava)."""
        from unittest.mock import patch
        self._desligar(self.v_ana)
        consultas = []
        original = type(self.env.cr).execute

        def espiao(cr, query, params=None, *args, **kwargs):
            consultas.append((str(query), params))
            return original(cr, query, params, *args, **kwargs)

        with patch.object(type(self.env.cr), "execute", espiao):
            self.v_ana.with_user(self.admin).gz_desfazer_saida("engano")
        travas = [p for q, p in consultas if "pg_advisory_xact_lock" in q]
        self.assertIn((73011, self.titular.id), [tuple(p) for p in travas])

    def test_a_saida_desfeita_nao_conta_troca_nem_quarentena(self):
        self._desligar(self.v_ana)
        self.v_ana.with_user(self.admin).gz_desfazer_saida("engano")
        agora = fields.Datetime.now()
        exclusoes, _trocas = self.Vinculo._gz_trocas_no_periodo(
            self.plano, self.titular, self.convenio, [], agora)
        self.assertEqual(exclusoes, 0, "a saída anulada não conta como troca")
        bruno = self._dep(self._gz_paciente("Bruno Exceções"))
        self.assertFalse(self._eventos(bruno, "inclusao").eh_troca,
                         "quem entra depois é inclusão a mais, não troca")
        # a quarentena também ignora: desligada pelo caminho do sistema (sem evento novo), a
        # reinclusão normal da Ana passa
        self.v_ana.sudo().with_context(gz_transferencia=marca_do_servidor()).write(
            {"ativo": False})
        self.v_ana.with_user(self.recepcao).write({"ativo": True})
        self.assertTrue(self.v_ana.ativo)

    def test_quem_pode_cada_excecao(self):
        """Conselho V3, OPS-3 (decisão do dono de 09/11 19:04): a recepção não abre nada; o
        GESTOR desfaz a saída feita por engano (pelo botão "Exceções", que ele vê), mas não
        reinclui sem quarentena; o administrador faz as duas."""
        self._desligar(self.v_ana)
        recepcao = self.v_ana.with_user(self.recepcao)
        with self.assertRaises(AccessError):
            recepcao.gz_desfazer_saida("engano")
        with self.assertRaises(AccessError):
            recepcao.gz_reincluir_sem_quarentena("engano")
        with self.assertRaises(AccessError):
            recepcao.action_gz_excecao_saida()
        with self.assertRaises(AccessError):
            self.env["gz.clinica.vinculo.excecao.wizard"].with_user(self.recepcao).create(
                {"vinculo_id": self.v_ana.id, "motivo": "x"})
        gestor = self.v_ana.with_user(self.gestor)
        with self.assertRaisesRegex(AccessError, "só do administrador"):
            gestor.gz_reincluir_sem_quarentena("engano")
        self.assertFalse(self.v_ana.ativo)
        vista = self.env["res.partner"].with_user(self.gestor).get_views(
            [(False, "form")])["views"]["form"]["arch"]
        self.assertIn('name="action_gz_excecao_saida"', vista, "o gestor vê o botão")
        acao = gestor.action_gz_excecao_saida()
        assistente = self.env["gz.clinica.vinculo.excecao.wizard"].with_user(self.gestor)\
            .with_context(acao["context"]).create({"motivo": "Desligada por engano."})
        self.assertFalse(assistente.e_admin, "o gestor só desfaz")
        self.assertEqual(assistente.acao, "desfazer")
        assistente.action_confirmar()
        self.v_ana.invalidate_recordset()
        self.assertTrue(self.v_ana.ativo)
        [anulada] = self._eventos(self.v_ana, "exclusao_anulada")
        self.assertIn("desfeita por gestor_excecoes", anulada.motivo)
        # o assistente com "reincluir" escolhido à mão pelo gestor: o servidor recusa
        self._desligar(self.v_ana)
        assistente = self.env["gz.clinica.vinculo.excecao.wizard"].with_user(self.gestor).create(
            {"vinculo_id": self.v_ana.id, "acao": "reincluir", "motivo": "forçado"})
        with self.assertRaises(AccessError):
            assistente.action_confirmar()

    def test_recusa_da_quarentena_diz_a_quem_levar(self):
        """Conselho V3, OPS-6: a recusa da quarentena tem a frase fixa — é regra do plano, só o
        administrador abre exceção, o gestor desfaz a saída por engano."""
        self._desligar(self.v_ana)
        with self.assertRaises(UserError) as erro, self.env.cr.savepoint():
            self.v_ana.with_user(self.recepcao).write({"ativo": True})
        texto = str(erro.exception)
        self.assertIn("A regra do plano impede", texto)
        self.assertIn("Só o administrador pode abrir exceção (com motivo)", texto)
        self.assertIn("o gestor pode desfazê-la", texto)

    def test_motivo_obrigatorio(self):
        self._desligar(self.v_ana)
        for motivo in ("", "   ", None):
            with self.subTest(motivo=motivo), self.assertRaisesRegex(UserError, "motivo"):
                self.v_ana.with_user(self.admin).gz_desfazer_saida(motivo)
            with self.subTest(motivo=motivo), self.assertRaisesRegex(UserError, "motivo"):
                self.v_ana.with_user(self.admin).gz_reincluir_sem_quarentena(motivo)

    def test_desfazer_recusa(self):
        Admin = self.v_ana.with_user(self.admin)
        with self.assertRaisesRegex(UserError, "já está ativo"):
            Admin.gz_desfazer_saida("engano")
        saida = self._desligar(self.v_ana)
        # outro fato depois da saída: não é a última
        self.Evento.sudo().create({
            "vinculo_id": self.v_ana.id, "paciente_id": self.ana.id,
            "titular_id": self.titular.id, "convenio_id": self.convenio.id,
            "tipo": "aviso_idade", "data": saida.data + relativedelta(seconds=1)})
        with self.assertRaisesRegex(UserError, "não é o último registro"):
            Admin.gz_desfazer_saida("engano")
        # a pessoa entrou noutro vínculo do convênio (outra família)
        outro_titular = self._gz_paciente("Outro Titular Exceções")
        self.Vinculo.create({"paciente_id": outro_titular.id, "convenio_id": self.convenio.id,
                             "numero_identificacao": "UC-EXC-2"})
        self.Vinculo.create({"paciente_id": self.ana.id, "convenio_id": self.convenio.id,
                             "tipo_titularidade": "dependente",
                             "titular_id": outro_titular.id, "numero_identificacao": "UC-EXC-2"})
        with self.assertRaisesRegex(UserError, "outro vínculo ativo"):
            Admin.gz_desfazer_saida("engano")

    def test_desfazer_recusa_titular_fora_e_limite(self):
        bia = self._dep(self._gz_paciente("Bia Exceções"))
        self._desligar(bia)
        for nome in ("Caio Exceções", "Duda Exceções"):
            self._dep(self._gz_paciente(nome))
        with self.assertRaisesRegex(UserError, "o limite do plano"):
            bia.with_user(self.admin).gz_desfazer_saida("engano")
        self._desligar(self.v_ana)
        self.v_tit.with_context(gz_motivo="teste").write({"ativo": False})
        with self.assertRaisesRegex(UserError, "não está ativo neste convênio"):
            self.v_ana.with_user(self.admin).gz_desfazer_saida("engano")

    # ── 2. Reincluir sem quarentena ──────────────────────────────────────
    def test_reincluir_sem_quarentena_so_o_administrador(self):
        self._desligar(self.v_ana)
        with self.assertRaisesRegex(UserError, "só pode voltar a partir de"), \
                self.env.cr.savepoint():
            self.v_ana.with_user(self.recepcao).write({"ativo": True})
        self.v_ana.invalidate_recordset()
        self.assertFalse(self.v_ana.ativo, "para quem não é admin, nada muda")
        self.v_ana.with_user(self.admin).gz_reincluir_sem_quarentena(
            "Volta autorizada: saiu por erro da cooperativa.")
        self.v_ana.invalidate_recordset()
        self.assertTrue(self.v_ana.ativo)
        self.assertEqual(self.v_ana.data_adesao, self.hoje, "reinclusão: o prazo recomeça")
        inclusao = self._eventos(self.v_ana, "inclusao").sorted("id")[-1]
        self.assertIn("Quarentena dispensada pelo administrador admin_excecoes", inclusao.motivo)
        self.assertIn("erro da cooperativa", inclusao.motivo)
        self.assertTrue(inclusao.eh_troca, "segue as regras: volta no lugar de quem saiu = troca")

    def test_marca_do_cliente_nao_dispensa_a_quarentena(self):
        self._desligar(self.v_ana)
        with self.assertRaisesRegex(UserError, "só pode voltar a partir de"), \
                self.env.cr.savepoint():
            self.v_ana.with_user(self.admin).with_context(
                gz_quarentena_dispensada=True, gz_quarentena_motivo="forjado").write(
                {"ativo": True})
