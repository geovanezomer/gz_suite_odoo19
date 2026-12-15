# -*- coding: utf-8 -*-
"""Estados, cancelamento estruturado e falta (tarefa T2, upgrade clínico).

Os sete VERMELHOS da decisão (§4.2 T2) são os métodos `test_v1_…` a
`test_v7_…`: cada um falha contra o código da onda 0. Os demais provam as
regras em volta da porta única `gz_cancelar(motivo, observacao, canal,
quem)`:

* motivo, quem, canal, data e antecedência ficam em campo, não só no
  histórico — é o que o relatório de faltas e cancelamentos agrupa;
* "quem" sai do motivo (QUEM_POR_MOTIVO) e, no "outro", do canal;
* os quatro códigos antigos (assistente v83, MCP, extensão) continuam
  aceitos;
* a rotina de falta é UMA, respeita a filial e transforma "avisou que não
  vem" em cancelamento pelo paciente;
* falta só depois do horário, no modelo.

Rodar: --test-tags gz_up_t2
"""
import importlib.util
from datetime import timedelta
from pathlib import Path

from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools.safe_eval import safe_eval

from .comum import GzClinicaTestCase
from .comum import marca_do_servidor

MIGRACOES = Path(__file__).resolve().parents[1] / "migrations" / "19.0.84.0.0"
MIGRACAO_POST40 = MIGRACOES / "post-40-cancelamento.py"
MIGRACAO_POST45 = MIGRACOES / "post-45-cron_falta.py"
ESTADOS_CANCELAVEIS = ("agendada", "sala_espera", "aguardando_triagem",
                       "em_triagem", "aguardando_medico")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t2")
class TestEstadosCancelamento(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.empresa.write({
            "gz_validar_agenda_profissional": False,
            "gz_falta_automatica": True,
            "gz_falta_tolerancia_horas": 2,
        })
        cls.medico = cls.env["hr.employee"].create({
            "name": "Dra. Cancelamento (T2)", "is_profissional_saude": True,
            "company_id": cls.empresa.id})
        cls.paciente = cls._gz_paciente("Paciente Cancelamento (T2)")
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Wizard = cls.env["gz.clinica.cancelar.consulta.wizard"]

    def setUp(self):
        super().setUp()
        self._n = 0

    # ── fixtures ──────────────────────────────────────────────────────
    def _consulta(self, horas=48, exato=False, **vals):
        """Consulta daqui a `horas` (negativo = no passado).

        Cada chamada cai num dia diferente (afastando-se de "agora") — o
        mesmo profissional não pode ter duas consultas sobrepostas. Com
        `exato=True` fica a `horas` de agora, sem o dia extra (quem chama
        evita a sobreposição). No passado, a consulta nasce no futuro e é empurrada para
        trás com a válvula documentada da regra de data passada
        (`gz_recompute_interno`), como o tempo faria.
        """
        self._n += 1
        sentido = 1 if horas >= 0 else -1
        dias = 0 if exato else sentido * self._n
        inicio = (fields.Datetime.now().replace(second=0)
                  + timedelta(hours=horas, days=dias))
        dados = {
            "paciente_id": self.paciente.id, "profissional_id": self.medico.id,
            "company_id": self.empresa.id, "duracao_minutos": 30,
            "data_hora": inicio if horas >= 0 else
            fields.Datetime.now() + timedelta(days=60 + self._n),
        }
        dados.update(vals)
        consulta = self.Consulta.create(dados)
        if horas < 0:
            consulta.with_context(gz_recompute_interno=marca_do_servidor()).write(
                {"data_hora": inicio})
        return consulta

    def _em_atendimento(self):
        c = self.Consulta.create({
            "paciente_id": self.paciente.id, "profissional_id": self.medico.id,
            "company_id": self.empresa.id, "duracao_minutos": 30})
        c.action_fazer_checkin()
        if c.estado == "sala_espera":
            c.action_chamar_para_triagem()
        c.action_iniciar_triagem()
        c.action_concluir_triagem()
        c.action_chamar_paciente()
        self.assertEqual(c.estado, "em_atendimento")
        return c

    def _nota_de_cancelamento(self, registro):
        corpos = [b for b in registro.message_ids.mapped("body")
                  if "Consulta cancelada" in (b or "")]
        self.assertTrue(corpos, "Nenhuma nota de cancelamento no histórico")
        return str(corpos[0])

    def _usuario(self, login, *grupos):
        return self.env["res.users"].create({
            "name": login, "login": login,
            "group_ids": [(6, 0, [self.env.ref(g).id for g in grupos])],
        })

    # ══════════════════════════════════════════════════════════════════
    # Vermelhos declarados (decisao_admin §4.2 T2)
    # ══════════════════════════════════════════════════════════════════
    def test_v1_assistente_recusa_cancelar_em_atendimento(self):
        """O assistente gravava `estado = 'cancelada'` direto e furava a
        máquina de estados: dava para cancelar quem estava no consultório."""
        c = self._em_atendimento()
        wiz = self.Wizard.create(
            {"consulta_id": c.id, "motivo": "paciente_desmarcou"})
        with self.assertRaisesRegex(
                UserError, "atendimento iniciado não pode ser cancelada"):
            wiz.action_confirmar()
        self.assertEqual(c.estado, "em_atendimento")

    def test_v2_observacao_chega_escapada_no_chatter(self):
        """`Markup(f"…{observacao}")` publicava HTML digitado pelo usuário."""
        c = self._consulta(48)
        self.Wizard.create({
            "consulta_id": c.id, "motivo": "paciente_desmarcou",
            "observacao": "Gripe <b>forte</b>"}).action_confirmar()
        for registro in (c, self.paciente):
            nota = self._nota_de_cancelamento(registro)
            self.assertIn("Gripe &lt;b&gt;forte&lt;/b&gt;", nota)
            self.assertNotIn("<b>forte</b>", nota)

    def test_v3_motivo_quem_canal_data_e_antecedencia_gravados(self):
        """O motivo ia só para o histórico — o relatório não agrupava."""
        c = self._consulta(48)
        antes = fields.Datetime.now()
        self.Wizard.create({
            "consulta_id": c.id, "motivo": "clinica_desmarcou",
            "observacao": "Agenda reorganizada"}).action_confirmar()
        depois = fields.Datetime.now()
        self.assertEqual(c.estado, "cancelada")
        self.assertEqual(c.gz_cancelamento_motivo, "clinica_desmarcou")
        self.assertEqual(c.gz_cancelamento_quem, "clinica")
        self.assertEqual(c.gz_cancelamento_canal, "recepcao")
        self.assertEqual(c.gz_cancelamento_obs, "Agenda reorganizada")
        self.assertTrue(antes <= c.gz_cancelado_em <= depois)
        esperado = (c.data_hora - c.gz_cancelado_em).total_seconds() / 3600
        self.assertAlmostEqual(c.gz_cancelamento_antecedencia_h, esperado,
                               delta=0.02)
        self.assertGreater(c.gz_cancelamento_antecedencia_h, 48)

    def test_v4_filial_sem_falta_automatica_nenhum_cron_marca(self):
        """Havia DUAS rotinas: a diária ignorava a opção da filial."""
        self.empresa.gz_falta_automatica = False
        c = self._consulta(-48)
        crons = self.env["ir.cron"].with_context(active_test=False).search(
            [("model_id.model", "=", "gz.clinica.consulta")]).filtered(
            lambda k: "falta" in (k.code or ""))
        self.assertTrue(crons, "Nenhuma rotina de falta encontrada")
        for cron in crons:
            cron.ir_actions_server_id.run()
        self.assertEqual(c.estado, "agendada")
        self.assertEqual(len(crons), 1, "Uma rotina de falta só")
        self.assertFalse(self.env.ref("gz_clinica.cron_marcar_faltas",
                                      raise_if_not_found=False))

    def test_v5_falta_antes_do_horario_e_recusada(self):
        c = self._consulta(24)
        with self.assertRaisesRegex(UserError, "depois do horário"):
            c.action_marcar_falta()
        self.assertEqual(c.estado, "agendada")

    def test_v6_desmarcou_vencida_vira_cancelada_e_nao_falta(self):
        """Quem avisou que não vem não faltou: cancelou com aviso."""
        c = self._consulta(-5)
        c.write({"gz_confirmada": "desmarcou",
                 "gz_confirmada_canal": "whatsapp",
                 "gz_confirmada_em": c.data_hora - timedelta(hours=25)})
        self.Consulta._cron_gz_marcar_faltas()
        self.assertEqual(c.estado, "cancelada")
        self.assertEqual(c.gz_cancelamento_motivo, "paciente_desmarcou")
        self.assertEqual(c.gz_cancelamento_quem, "paciente")
        self.assertEqual(c.gz_cancelamento_canal, "whatsapp")
        self.assertFalse(c.gz_falta_automatica)
        # A antecedência é a do AVISO, não a da rodada da rotina.
        self.assertAlmostEqual(c.gz_cancelamento_antecedencia_h, 25.0,
                               delta=0.02)

    def test_v7_codigo_legado_clinica_desmarcou_e_aceito(self):
        c = self._consulta(30)
        self.assertTrue(c.gz_cancelar("clinica_desmarcou"))
        self.assertEqual(c.estado, "cancelada")
        self.assertEqual(c.gz_cancelamento_motivo, "clinica_desmarcou")
        self.assertEqual(c.gz_cancelamento_quem, "clinica")
        # Os quatro códigos que o MCP e a extensão mandam, pelo assistente.
        for codigo in ("paciente_desmarcou", "clinica_desmarcou",
                       "erro_agendamento", "outro"):
            c = self._consulta(30)
            self.Wizard.create(
                {"consulta_id": c.id, "motivo": codigo}).action_confirmar()
            self.assertEqual(c.estado, "cancelada", codigo)
            self.assertEqual(c.gz_cancelamento_motivo, codigo)

    # ══════════════════════════════════════════════════════════════════
    # Porta única: regras de motivo, quem e canal
    # ══════════════════════════════════════════════════════════════════
    def test_quem_vem_do_motivo(self):
        for motivo, quem in (("paciente_desmarcou", "paciente"),
                             ("paciente_resolveu", "paciente"),
                             ("profissional_ausente", "profissional"),
                             ("clinica_desmarcou", "clinica"),
                             ("erro_agendamento", "clinica")):
            c = self._consulta(30)
            c.gz_cancelar(motivo, canal="telefone")
            self.assertEqual(c.gz_cancelamento_quem, quem, motivo)
            self.assertEqual(c.gz_cancelamento_canal, "telefone")

    def test_outro_quem_pelo_canal_ou_informado(self):
        for canal, quem in (("portal", "paciente"), ("app", "paciente"),
                            ("whatsapp", "paciente"), ("telefone", "clinica"),
                            ("recepcao", "clinica")):
            c = self._consulta(30)
            c.gz_cancelar("outro", canal=canal)
            self.assertEqual(c.gz_cancelamento_quem, quem, canal)
        c = self._consulta(30)
        c.gz_cancelar("outro", canal="telefone", quem="profissional")
        self.assertEqual(c.gz_cancelamento_quem, "profissional")

    def test_quem_incoerente_com_o_motivo_e_recusado(self):
        c = self._consulta(30)
        with self.assertRaisesRegex(UserError, "sempre"):
            c.gz_cancelar("paciente_desmarcou", quem="clinica")
        self.assertEqual(c.estado, "agendada")

    def test_motivo_ou_canal_desconhecido_e_recusado(self):
        c = self._consulta(30)
        with self.assertRaisesRegex(UserError, "Motivo de cancelamento"):
            c.gz_cancelar("qualquer")
        with self.assertRaisesRegex(UserError, "Canal"):
            c.gz_cancelar("outro", canal="pombo")
        self.assertEqual(c.estado, "agendada")
        self.assertFalse(c.gz_cancelamento_motivo)

    def test_contexto_gz_motivo_cancelamento_continua_valendo(self):
        """`action_confirmar_cancelamento` + contexto `gz_motivo_cancelamento`
        é contrato de outros módulos (portal, triagem): o código vira
        motivo; texto livre vira "outro" com o texto no detalhe."""
        c = self._consulta(30)
        c.with_context(gz_motivo_cancelamento="erro_agendamento"
                       ).action_confirmar_cancelamento()
        self.assertEqual(c.gz_cancelamento_motivo, "erro_agendamento")
        self.assertFalse(c.gz_cancelamento_obs)
        c = self._consulta(30)
        c.with_context(gz_motivo_cancelamento="Viajei"
                       ).action_confirmar_cancelamento()
        self.assertEqual(c.gz_cancelamento_motivo, "outro")
        self.assertEqual(c.gz_cancelamento_obs, "Viajei")
        c = self._consulta(30)
        c.action_confirmar_cancelamento()
        self.assertEqual(c.gz_cancelamento_motivo, "outro")

    def test_portal_cancela_como_paciente(self):
        """O portal chama com `sudo()`, mas o usuário continua o paciente."""
        portal = self._usuario("gz_t2_portal", "base.group_portal")
        c = self._consulta(30)
        c.with_user(portal).sudo().with_context(
            gz_motivo_cancelamento="Tive um imprevisto"
        ).action_confirmar_cancelamento()
        self.assertEqual(c.estado, "cancelada")
        self.assertEqual(c.gz_cancelamento_canal, "portal")
        self.assertEqual(c.gz_cancelamento_quem, "paciente")
        self.assertEqual(c.gz_cancelamento_motivo, "outro")
        self.assertEqual(c.gz_cancelamento_obs, "Tive um imprevisto")

    def test_canal_do_contexto(self):
        c = self._consulta(30)
        c.with_context(gz_canal="assistente").gz_cancelar("outro")
        self.assertEqual(c.gz_cancelamento_canal, "assistente")

    def test_quem_nao_tem_papel_nao_cancela(self):
        """A porta é pública por RPC: a guarda fica no método."""
        comum = self._usuario("gz_t2_comum", "base.group_user")
        c = self._consulta(30)
        with self.assertRaisesRegex(AccessError, "Esta ação é da"):
            c.with_user(comum).gz_cancelar("outro")
        self.assertEqual(c.estado, "agendada")

    def test_cancelar_de_novo_nao_reescreve_o_motivo(self):
        """Duplo clique, ou dois usuários na mesma tela."""
        c = self._consulta(30)
        c.gz_cancelar("erro_agendamento")
        c.gz_cancelar("paciente_desmarcou")
        self.assertEqual(c.gz_cancelamento_motivo, "erro_agendamento")
        self.assertEqual(len([b for b in c.message_ids.mapped("body")
                              if "Consulta cancelada" in (b or "")]), 1)

    def test_falta_nao_se_cancela_e_a_mensagem_diz_o_caminho(self):
        c = self._consulta(-3)
        c.action_marcar_falta()
        with self.assertRaisesRegex(UserError, "Reabrir"):
            c.gz_cancelar("paciente_desmarcou")
        self.assertEqual(c.estado, "falta")

    def test_reabrir_limpa_o_cancelamento(self):
        c = self._consulta(30)
        c.gz_cancelar("clinica_desmarcou", observacao="Sem sala")
        c.action_reabrir()
        self.assertEqual(c.estado, "agendada")
        self.assertFalse(c.gz_cancelamento_motivo)
        self.assertFalse(c.gz_cancelamento_quem)
        self.assertFalse(c.gz_cancelamento_obs)
        self.assertFalse(c.gz_cancelado_em)

    def test_profissional_ausente_cancela_pela_clinica(self):
        c = self._consulta(-5)
        dia = c._gz_data_local()
        self.env["gz.clinica.profissional.ausencia"].create({
            "profissional_id": self.medico.id, "motivo": "pontual",
            "dia_inteiro": True, "data_inicio": dia - timedelta(days=1),
            "data_fim": dia + timedelta(days=1)})
        self.Consulta._cron_gz_marcar_faltas()
        self.assertEqual(c.estado, "cancelada")
        self.assertEqual(c.gz_cancelamento_motivo, "profissional_ausente")
        self.assertEqual(c.gz_cancelamento_quem, "profissional")
        self.assertIn("ausente", c.gz_cancelamento_obs)
        self.assertIn("não conta como falta",
                      self._nota_de_cancelamento(c).lower())

    def test_falta_depois_do_horario_e_aceita(self):
        c = self._consulta(-1)
        c.action_marcar_falta()
        self.assertEqual(c.estado, "falta")

    def test_rotina_marca_falta_so_depois_da_tolerancia(self):
        dentro = self._consulta(-1, exato=True)    # tolerância de 2 h
        vencida = self._consulta(-3, exato=True)
        self.Consulta._cron_gz_marcar_faltas()
        self.assertEqual(dentro.estado, "agendada")
        self.assertEqual(vencida.estado, "falta")
        self.assertTrue(vencida.gz_falta_automatica)

    def test_rotina_respeita_o_limite(self):
        for _i in range(3):
            self._consulta(-4)
        self.assertEqual(self.Consulta._cron_gz_marcar_faltas(limite=2), 2)

    def test_pode_marcar_falta(self):
        self.assertFalse(self._consulta(24).gz_pode_marcar_falta)
        self.assertTrue(self._consulta(-1).gz_pode_marcar_falta)
        c = self._consulta(-1)
        c.action_marcar_falta()
        self.assertFalse(c.gz_pode_marcar_falta)

    # ══════════════════════════════════════════════════════════════════
    # Triagem, tela e configuração
    # ══════════════════════════════════════════════════════════════════
    def test_triagem_abre_o_assistente_com_motivo(self):
        """Antes cancelava sem motivo; agora abre o mesmo assistente."""
        c = self._consulta(-1)
        c.action_fazer_checkin()
        if c.estado == "sala_espera":
            c.action_chamar_para_triagem()
        c.action_iniciar_triagem()
        triagem = self.env["gz.clinica.triagem"].create({"consulta_id": c.id})
        acao = triagem.action_cancelar_atendimento()
        self.assertEqual(acao["res_model"],
                         "gz.clinica.cancelar.consulta.wizard")
        wiz = self.Wizard.with_context(**acao["context"]).create(
            {"motivo": "paciente_desmarcou"})
        self.assertEqual(wiz.consulta_id, c)
        wiz.action_confirmar()
        self.assertEqual(c.estado, "cancelada")

    def test_triagem_recusa_cancelar_atendimento_em_curso(self):
        c = self._em_atendimento()
        triagem = self.env["gz.clinica.triagem"].create({"consulta_id": c.id})
        with self.assertRaisesRegex(UserError, "atendimento iniciado"):
            triagem.action_cancelar_atendimento()

    def test_botoes_da_consulta(self):
        """A9: "Marcar falta" só depois do horário e fora de aguardando
        médico; "Cancelar" fora de em_atendimento. A14: o texto de
        finalizar não promete cancelamento."""
        arch = etree.fromstring(self.Consulta.get_view(
            self.env.ref("gz_clinica.view_consulta_form").id, "form")["arch"])
        acao = self.env.ref("gz_clinica.action_cancelar_consulta_wizard")
        cancelar = arch.xpath("//header/button[@name='%s']" % acao.id)
        falta = arch.xpath("//header/button[@name='action_marcar_falta']")
        finalizar = arch.xpath(
            "//header/button[@name='action_finalizar_atendimento']")
        self.assertTrue(cancelar and falta and finalizar)
        estados = dict(self.Consulta._fields["estado"].selection)
        for estado in estados:
            visivel = not safe_eval(cancelar[0].get("invisible"),
                                    {"estado": estado})
            self.assertEqual(visivel, estado in ESTADOS_CANCELAVEIS, estado)
        self.assertTrue(safe_eval(falta[0].get("invisible"), {
            "estado": "agendada", "gz_pode_marcar_falta": False}))
        self.assertFalse(safe_eval(falta[0].get("invisible"), {
            "estado": "agendada", "gz_pode_marcar_falta": True}))
        confirmar = finalizar[0].get("confirm")
        self.assertNotIn("apenas cancelada", confirmar)
        self.assertIn("reabertura", confirmar)

    def test_configuracao_de_falta_aparece_uma_vez(self):
        self.assertFalse(self.env.ref(
            "gz_clinica.view_res_config_settings_falta",
            raise_if_not_found=False))

    def test_assistente_oferece_os_motivos_novos(self):
        motivos = dict(self.Wizard._fields["motivo"].selection)
        for codigo in ("paciente_desmarcou", "paciente_resolveu",
                       "profissional_ausente", "clinica_desmarcou",
                       "erro_agendamento", "outro"):
            self.assertIn(codigo, motivos)

    # ══════════════════════════════════════════════════════════════════
    # Migração post-40: motivo tirado do histórico
    # ══════════════════════════════════════════════════════════════════
    @staticmethod
    def _migracao(caminho):
        spec = importlib.util.spec_from_file_location(
            "gz_clinica_" + caminho.stem.replace("-", "_"), caminho)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo

    def _post40(self):
        return self._migracao(MIGRACAO_POST40)

    def test_post40_le_o_historico_da_v83(self):
        ler = self._post40().ler_cancelamento
        casos = {
            "<p>❌ <b>Consulta cancelada</b> — MED/MTZ/2026/0016<br>Motivo: "
            "Paciente desmarcou<br>Obs: Gripe <b>forte</b></p>":
                ("paciente_desmarcou", "Gripe forte"),
            "<p>❌ <b>Consulta cancelada</b> — ODO/MTZ/2026/0017<br>Motivo: "
            "Clínica desmarcou</p>": ("clinica_desmarcou", None),
            "<p>❌ <b>Consulta cancelada</b> — MED/MTZ/2026/0037<br>Motivo: "
            "Erro de agendamento</p>": ("erro_agendamento", None),
            "<p>❌ <b>Consulta cancelada</b> — MED/MTZ/2026/0038<br>Motivo: "
            "Outro<br>Obs: Paciente pediu por e-mail</p>":
                ("outro", "Paciente pediu por e-mail"),
            "<p>❌ <b>Consulta cancelada</b> — ODO/MTZ/2026/0039</p>":
                ("outro", None),
            "<p>❌ <b>Cancelada pela clínica</b> — Dra. Clara ausente (falta "
            "do paciente revertida). Não conta como falta do paciente; "
            "remarque com ele.</p>":
                ("profissional_ausente",
                 "Dra. Clara ausente (falta do paciente revertida)"),
            "<p>❌ <b>Consulta cancelada</b> — X<br>Motivo: Agendado por "
            "engano</p>": ("erro_agendamento", None),
            "<p>❌ <b>Consulta cancelada</b> — X<br>Motivo: Mudou de "
            "cidade</p>": ("outro", "Mudou de cidade"),
        }
        for corpo, esperado in casos.items():
            self.assertEqual(ler(corpo), esperado, corpo)
        self.assertIsNone(ler("<p>✅ <b>Check-in realizado</b></p>"))

    def test_post40_preenche_sem_reescrever(self):
        """Roda na base: consulta cancelada sem motivo recebe o do
        histórico; a que já tem motivo não é tocada."""
        # Como a v83 deixava: estado gravado direto, motivo só no histórico.
        antiga = self._consulta(30)
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET estado = 'cancelada' "
            "WHERE id = %s", (antiga.id,))
        self.env["mail.message"].create({
            "model": "gz.clinica.consulta", "res_id": antiga.id,
            "message_type": "comment",
            "body": "<p>❌ <b>Consulta cancelada</b> — %s<br>Motivo: "
                    "Clínica desmarcou<br>Obs: Sem sala</p>" % antiga.name,
        })
        sem_historico = self._consulta(32)
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET estado = 'cancelada' "
            "WHERE id = %s", (sem_historico.id,))
        nova = self._consulta(31)
        nova.gz_cancelar("erro_agendamento", observacao="Duplicada")
        self.env.flush_all()
        self.env.invalidate_all()
        self._post40().migrate(self.env.cr, "19.0.83.0.0")
        self.env.invalidate_all()
        self.assertEqual(antiga.gz_cancelamento_motivo, "clinica_desmarcou")
        self.assertEqual(antiga.gz_cancelamento_quem, "clinica")
        self.assertEqual(antiga.gz_cancelamento_obs, "Sem sala")
        self.assertTrue(antiga.gz_cancelado_em)
        self.assertGreater(antiga.gz_cancelamento_antecedencia_h, 0)
        self.assertEqual(sem_historico.gz_cancelamento_motivo, "outro")
        self.assertEqual(sem_historico.gz_cancelamento_quem, "clinica")
        self.assertEqual(nova.gz_cancelamento_motivo, "erro_agendamento")
        self.assertEqual(nova.gz_cancelamento_obs, "Duplicada")

    # ══════════════════════════════════════════════════════════════════
    # Migração post-45: o cron diário antigo sai
    # ══════════════════════════════════════════════════════════════════
    def test_post45_apaga_o_cron_antigo_e_a_acao(self):
        """Recria o registro como a v83 o deixava (noupdate, com xmlid) e
        roda a migração: cron, ação de servidor e xmlids saem."""
        cron = self.env["ir.cron"].create({
            "name": "Clínica: marcar faltas automáticas (v83)",
            "model_id": self.env["ir.model"]._get_id("gz.clinica.consulta"),
            "state": "code", "code": "model.cron_marcar_faltas_automaticas()",
            "interval_number": 1, "interval_type": "days"})
        acao = cron.ir_actions_server_id
        self.env["ir.model.data"].create([
            {"module": "gz_clinica", "name": "cron_marcar_faltas",
             "model": "ir.cron", "res_id": cron.id, "noupdate": True},
            {"module": "gz_clinica",
             "name": "cron_marcar_faltas_ir_actions_server",
             "model": "ir.actions.server", "res_id": acao.id,
             "noupdate": True}])
        self._migracao(MIGRACAO_POST45).migrate(self.env.cr, "19.0.83.0.0")
        self.assertFalse(cron.exists())
        self.assertFalse(acao.exists())
        self.assertFalse(self.env["ir.model.data"].search_count([
            ("module", "=", "gz_clinica"),
            ("name", "in", ("cron_marcar_faltas",
                            "cron_marcar_faltas_ir_actions_server"))]))
        # Rodar de novo (base já limpa) não é erro.
        self._migracao(MIGRACAO_POST45).migrate(self.env.cr, "19.0.83.0.0")
