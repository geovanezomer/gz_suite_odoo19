# -*- coding: utf-8 -*-
"""FI1 (20/10/2026, pacote 2010b): remessa do titular, botão "Reabrir com justificativa" e evolução
do médico sem "Criação de contatos".

Achados da auditoria funcional 2010a (`auditoria_funcional_1710b.md`, seção "Auditoria funcional
2010a"; decisões em `decisao_i1.md`):

1. **H2-M2 — a linha CANCELADO do titular caía no dependente.** `_gz_conciliar` casava por UC com
   `limit=1`, e a ordem do vínculo (`ativo desc, id desc`) punha o dependente mais novo primeiro:
   "Desativar convênio" tirava só ele, e o titular que a cooperativa cancelou — quem autoriza o
   desconto na fatura — ficava ativo, sem multa nem termo. Agora, dentro da UC, o vínculo da linha é
   o da pessoa com o CPF da linha; sem CPF (ou sem casar), o TITULAR da UC. A saída do titular é o
   caminho de sempre (`gz_cancelar_contrato`: multa, cascata dos dependentes).
2. **H2-M1 — "Reabrir com justificativa" não existia em tela nenhuma.** O assistente
   (`action_gz_reabrir_com_registro`) funcionava, mas nenhuma view o chamava, e o aviso da consulta
   finalizada mandava usá-lo. Agora o botão está no cabeçalho da consulta finalizada, só para quem o
   ACL do assistente deixa (Administrador da Clínica e o administrador do sistema).
3. **OBS-1 — o médico sem "Criação de contatos" não gravava a evolução.** O SOAP postava
   "Prontuário atualizado" na ficha do paciente como o próprio usuário, e o `mail` exige escrita no
   contato para postar (`_mail_post_access = 'write'`): AccessError. Agora o rastro na ficha vai pelo
   caminho do fluxo (`_gz_registrar_no_paciente`): em `sudo`, depois da gravação que conferiu o
   acesso à consulta, com o autor = o usuário — e continua registro clínico.

Rodar: --test-tags gz_up_fi1
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from .comum import GzClinicaTestCase, marca_do_servidor
from .test_ff3_marcas_filiacao import _Familia

BOTAO = "action_gz_reabrir_com_registro"
ROTULO = "Reabrir com justificativa"


def _cpf(nove):
    """CPF válido (com os dígitos verificadores) a partir de 9 dígitos, formatado."""
    numeros = [int(c) for c in nove]
    for peso in (10, 11):
        soma = sum(n * (peso - i) for i, n in enumerate(numeros))
        resto = (soma * 10) % 11
        numeros.append(0 if resto == 10 else resto)
    s = "".join(map(str, numeros))
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:])


def _digitos(cpf):
    return "".join(c for c in cpf if c.isdigit())


# ═══════════════════════════════════════════════════════════════════════════════
# 1. H2-M2 — a remessa casa a linha com a pessoa certa da UC
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fi1")
class TestFI1RemessaDoTitular(_Familia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.convenio.is_cooperativa = True
        cls.n = 0

    def _familia_da_uc(self):
        """Titular (com o aceite: a multa é cobrável) e DOIS dependentes na mesma UC, como o
        sistema os deixa — o dependente mais novo é o último criado (o primeiro na ordem)."""
        type(self).n += 1
        uc = "4001%04d" % self.n
        titular = self._pessoa("Rubens Titular FI1 %02d" % self.n,
                               vat=_cpf("1112223%02d" % self.n))
        v_tit = self.Vinculo.create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": uc, "data_adesao": self.hoje - relativedelta(months=3)})
        v_tit.gz_registrar_aceite("presencial", "termo de teste FI1")
        deps = self.Vinculo.browse()
        for i, nome in enumerate(("Rosana", "Renato"), start=1):
            deps |= self.Vinculo.create({
                "paciente_id": self._pessoa(
                    "%s Dependente FI1 %02d" % (nome, self.n), com_nomes=True,
                    vat=_cpf("33344%d5%02d" % (i, self.n))).id,
                "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
                "titular_id": titular.id, "numero_identificacao": uc})
        # Premissa do achado: a ordem do vínculo põe o dependente mais novo primeiro.
        self.assertEqual(self.Vinculo.search([("numero_identificacao", "=", uc)], limit=1),
                         deps[-1])
        return uc, v_tit, deps

    def _linha(self, uc, cpf, situacao="cancelado", nome="Nome da cooperativa"):
        """Uma remessa por linha (a mesma UC duas vezes na remessa seria "duplicada"), conciliada
        pelo botão da tela, como o gestor faz."""
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.convenio.id, "competencia": "2026-10"})
        linha = self.env["gz.clinica.convenio.remessa.linha"].create({
            "remessa_id": remessa.id, "uc": uc, "cpf": cpf, "nome": nome,
            "competencia": "2026-10", "situacao": situacao})
        remessa.with_user(self.gestor).action_gz_conciliar()
        return linha

    def _assert_familia_cancelada(self, v_tit, deps):
        eventos = self._eventos(v_tit)
        self.assertFalse(v_tit.ativo, "o titular que a cooperativa cancelou sai")
        self.assertEqual(eventos.count("cancelamento"), 1, eventos)
        self.assertEqual(eventos.count("multa"), 1, "a multa do plano é calculada (%s)" % eventos)
        cancelamento = self.Evento.search([("vinculo_id", "=", v_tit.id),
                                           ("tipo", "=", "cancelamento")])
        self.assertIn("Cancelado pela cooperativa", cancelamento.motivo or "")
        for dep in deps:
            self.assertFalse(dep.ativo, "a cascata do titular leva %s" % dep.paciente_id.name)
            self.assertEqual(self._eventos(dep).count("exclusao"), 1)

    def test_linha_com_o_cpf_do_titular_e_do_titular_e_derruba_a_familia(self):
        """O caso do auditor (Rubens → saía a Rosana): a linha CANCELADO com o CPF do titular."""
        uc, v_tit, deps = self._familia_da_uc()
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat))
        self.assertEqual(linha.carteirinha_id, v_tit, "a linha é do titular, não do dependente")
        self.assertEqual(linha.paciente_id, v_tit.paciente_id,
                         "a tela da remessa mostra o titular na linha")
        self.assertEqual(linha.divergencia, "cancelado_ativo")
        linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self._assert_familia_cancelada(v_tit, deps)
        self.assertTrue(linha.resolvida)

    def test_a_administradora_sem_criacao_de_contatos_desativa_pela_remessa(self):
        """O perfil como o administrador o dá: Administrador da Clínica sem "Criação de contatos" —
        o aviso "Convênio desativado" na ficha não pode exigir escrita no contato (OBS-1)."""
        gestora = new_test_user(self.env, login="fi1_gestora_remessa",
                                groups="base.group_user,gz_clinica.group_gestor")
        self.assertFalse(gestora.has_group("base.group_partner_manager"))
        uc, v_tit, deps = self._familia_da_uc()
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat))
        linha.with_user(gestora).action_gz_desativar_carteirinha()
        self._assert_familia_cancelada(v_tit, deps)
        aviso = self.env["mail.message"].search([
            ("model", "=", "res.partner"), ("res_id", "=", v_tit.paciente_id.id),
            ("body", "ilike", "Convênio desativado")])
        self.assertEqual(aviso.author_id, gestora.partner_id)
        self.assertTrue(aviso.gz_clinico)

    def test_cpf_formatado_ou_com_zeros_casa_pelos_digitos(self):
        uc, v_tit, deps = self._familia_da_uc()
        linha = self._linha(uc, v_tit.paciente_id.vat)       # "111.222.3xx-yy" como veio
        self.assertEqual(linha.carteirinha_id, v_tit)

    def test_linha_sem_cpf_e_do_titular(self):
        """A CERGAPA não manda CPF: a linha da UC é do titular — filtro, nunca a ordem."""
        uc, v_tit, deps = self._familia_da_uc()
        linha = self._linha(uc, "")
        self.assertEqual(linha.carteirinha_id, v_tit)
        self.assertEqual(linha.paciente_id, v_tit.paciente_id)
        linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self._assert_familia_cancelada(v_tit, deps)

    # "CPF de ninguém da UC → titular" saiu na FI2 (I1-B1, 2010b): a linha fica "sem cadastro na
    # clínica" para a recepção conferir (`test_fi2_rastro_remessa_documento.py`).

    def test_linha_com_o_cpf_de_um_dependente_tira_so_ele(self):
        uc, v_tit, deps = self._familia_da_uc()
        rosana, renato = deps
        linha = self._linha(uc, _digitos(rosana.paciente_id.vat))
        self.assertEqual(linha.carteirinha_id, rosana)
        self.assertEqual(linha.paciente_id, rosana.paciente_id)
        linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self.assertFalse(rosana.ativo)
        self.assertEqual(self._eventos(rosana).count("exclusao"), 1)
        self.assertTrue(v_tit.ativo, "a linha do dependente não cancela o titular")
        self.assertTrue(renato.ativo, "nem o outro dependente")
        self.assertNotIn("cancelamento", self._eventos(v_tit))

    def test_titular_que_ja_saiu_nao_e_trocado_por_dependente_ativo(self):
        """Linha CANCELADO sem CPF de uma família que já saiu: é do titular (inativo) — a linha não
        acusa "cancelado mas ativo" num dependente que ficou por outro motivo."""
        uc, v_tit, deps = self._familia_da_uc()
        v_tit.gz_cancelar_contrato("Saiu antes da remessa")
        self.assertFalse(v_tit.ativo)
        linha = self._linha(uc, "")
        self.assertEqual(linha.carteirinha_id, v_tit)
        self.assertFalse(linha.divergencia)

    def test_linha_ativa_conta_os_dependentes_da_uc(self):
        """Guarda: a linha ATIVO continua conferindo "dependentes cobrados × cadastrados"."""
        uc, v_tit, deps = self._familia_da_uc()
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.convenio.id, "competencia": "2026-10"})
        linha = self.env["gz.clinica.convenio.remessa.linha"].create({
            "remessa_id": remessa.id, "uc": uc, "cpf": "", "nome": "Rubens",
            "competencia": "2026-10", "situacao": "ativo", "dependentes": 1})
        remessa.with_user(self.gestor).action_gz_conciliar()
        self.assertEqual(linha.carteirinha_id, v_tit)
        self.assertEqual(linha.dependentes_cadastrados, 2)
        self.assertEqual(linha.divergencia, "dependentes")


# ═══════════════════════════════════════════════════════════════════════════════
# 2 e 3. Consulta: o botão "Reabrir com justificativa" e a evolução do médico
# ═══════════════════════════════════════════════════════════════════════════════
class _ConsultaFI1(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_validar_agenda_profissional = False

        def usuario(login, grupos):
            return new_test_user(cls.env, login=login, name=login.replace("_", " ").title(),
                                 email="%s@exemplo.test" % login,
                                 groups="base.group_user," + grupos,
                                 company_id=cls.empresa.id,
                                 company_ids=[(6, 0, cls.empresa.ids)])
        # Os perfis como o administrador os dá (`security.xml`): o médico SÓ com o grupo de
        # médico — sem "Criação de contatos" (`base.group_partner_manager`).
        cls.medico = usuario("fi1_medico", "gz_clinica.group_medico")
        cls.dentista = usuario("fi1_dentista", "gz_clinica.group_dentista")
        cls.outro_medico = usuario("fi1_outro_medico", "gz_clinica.group_medico")
        cls.gestor = usuario("fi1_gestor", "gz_clinica.group_gestor")
        cls.admin = usuario("fi1_admin", "base.group_system")
        cls.recepcao = usuario("fi1_recepcao", "gz_clinica.group_recepcao")
        cls.enfermagem = usuario("fi1_enfermagem", "gz_clinica.group_enfermagem")
        Emp = cls.env["hr.employee"]
        # A consulta é do médico (a regra `rule_consulta_profissional` só lhe mostra as dele).
        cls.prof = Emp.create({
            "name": "Dra. FI1", "is_profissional_saude": True, "tipo_profissional": "medico",
            "company_id": cls.empresa.id, "user_id": cls.medico.id})
        Emp.create({
            "name": "Dr. Outro FI1", "is_profissional_saude": True, "tipo_profissional": "medico",
            "company_id": cls.empresa.id, "user_id": cls.outro_medico.id})
        cls.paciente = cls._gz_paciente("Paciente FI1")
        cls.Consulta = cls.env["gz.clinica.consulta"]

    def _consulta(self, estado, dias=-1):
        type(self).n_consulta = getattr(type(self), "n_consulta", 0) + 1
        quando = fields.Datetime.now() + timedelta(days=dias, minutes=40 * type(self).n_consulta)
        consulta = self.Consulta.with_context(gz_recompute_interno=marca_do_servidor()).create({
            "paciente_id": self.paciente.id, "profissional_id": self.prof.id,
            "data_hora": quando, "company_id": self.empresa.id, "estado": estado})
        return self.Consulta.browse(consulta.id)

    def _mensagens_da_ficha(self, trecho):
        return self.env["mail.message"].search([
            ("model", "=", "res.partner"), ("res_id", "=", self.paciente.id),
            ("body", "ilike", trecho)])


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fi1")
class TestFI1BotaoReabrir(_ConsultaFI1):
    """H2-M1: o botão existe na consulta finalizada, só para quem o ACL do assistente permite."""

    def _arch(self, usuario):
        return self.Consulta.with_user(usuario).get_views([(False, "form")])[
            "views"]["form"]["arch"]

    def test_o_gestor_e_o_admin_tem_o_botao_e_ele_abre_o_assistente(self):
        for usuario in (self.gestor, self.admin):
            with self.subTest(usuario=usuario.login):
                arch = self._arch(usuario)
                self.assertIn('name="%s"' % BOTAO, arch)
                self.assertIn(ROTULO, arch)
                consulta = self._consulta("finalizada")
                acao = consulta.with_user(usuario).action_gz_reabrir_com_registro()
                self.assertEqual(acao["res_model"], "gz.clinica.consulta.reabrir.wizard")
                assistente = self.env[acao["res_model"]].with_user(usuario).with_context(
                    **acao["context"]).create({"motivo": "Corrigir a dose anotada no plano"})
                self.assertEqual(assistente.consulta_id, consulta)
                assistente.action_confirmar()
                self.assertEqual(consulta.estado, "em_atendimento")
                self.assertEqual(len(consulta.gz_versao_ids), 1)

    def test_o_botao_aparece_so_na_consulta_finalizada(self):
        from lxml import etree
        arch = etree.fromstring(self._arch(self.gestor))
        botao = arch.xpath("//header/button[@name='%s']" % BOTAO)
        self.assertEqual(len(botao), 1, "no cabeçalho da consulta")
        self.assertEqual(botao[0].get("invisible"), "estado != 'finalizada'")

    def test_quem_o_assistente_recusa_nao_ve_o_botao(self):
        """Médica, dentista, recepção e enfermagem: sem ACL do assistente, sem botão (antes, se
        houvesse, daria "Acesso negado")."""
        for usuario in (self.medico, self.dentista, self.recepcao, self.enfermagem):
            with self.subTest(usuario=usuario.login):
                self.assertNotIn('name="%s"' % BOTAO, self._arch(usuario))
                with self.assertRaises(AccessError):
                    self.env["gz.clinica.consulta.reabrir.wizard"].with_user(usuario).create({
                        "consulta_id": self._consulta("finalizada").id,
                        "motivo": "Tentativa sem permissão de reabrir"})

    def test_o_aviso_e_as_recusas_citam_o_nome_do_botao(self):
        aviso = self.env.ref("gz_clinica.view_consulta_form_alertas").arch
        self.assertIn('"%s"' % ROTULO, aviso)
        consulta = self._consulta("finalizada")
        with self.assertRaisesRegex(UserError, '"%s"' % ROTULO):
            consulta.with_user(self.medico).write({"soap_s": "Reescrito depois"})
        with self.assertRaisesRegex(UserError, '"%s"' % ROTULO):
            consulta.with_user(self.gestor).action_reabrir()


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fi1")
class TestFI1EvolucaoDoMedico(_ConsultaFI1):
    """OBS-1: o médico só com o grupo de médico grava a evolução; o rastro na ficha é dele."""

    def test_o_medico_sem_criacao_de_contatos_grava_a_evolucao(self):
        self.assertFalse(self.medico.has_group("base.group_partner_manager"),
                         "premissa: o médico não tem \"Criação de contatos\"")
        consulta = self._consulta("em_atendimento")
        consulta.with_user(self.medico).write({
            "queixa_principal": "Dor de garganta", "soap_s": "Odinofagia há 2 dias",
            "soap_a": "Faringite"})
        self.assertEqual(consulta.soap_s, "Odinofagia há 2 dias")
        na_ficha = self._mensagens_da_ficha("Prontuário atualizado")
        self.assertEqual(len(na_ficha), 1)
        self.assertEqual(na_ficha.author_id, self.medico.partner_id, "o autor é o médico")
        self.assertTrue(na_ficha.gz_clinico, "continua registro clínico")
        self.assertIn("Odinofagia", na_ficha.body)
        na_consulta = consulta.message_ids.filtered(
            lambda m: "Prontuário atualizado" in (m.body or ""))
        self.assertEqual(len(na_consulta), 1)
        self.assertEqual(na_consulta.author_id, self.medico.partner_id)
        # e o registro continua protegido: o médico não o reescreve
        with self.assertRaises(UserError):
            na_ficha.with_user(self.medico).write({"body": "<p>outro texto</p>"})

    def test_o_dentista_sem_criacao_de_contatos_grava_a_evolucao(self):
        prof = self.env["hr.employee"].create({
            "name": "Dr. Dentista FI1", "is_profissional_saude": True,
            "tipo_profissional": "dentista", "company_id": self.empresa.id,
            "user_id": self.dentista.id})
        consulta = self.Consulta.with_context(gz_recompute_interno=marca_do_servidor()).create({
            "paciente_id": self.paciente.id, "profissional_id": prof.id,
            "data_hora": fields.Datetime.now() - timedelta(hours=2), "company_id": self.empresa.id,
            "estado": "em_atendimento"})
        self.Consulta.browse(consulta.id).with_user(self.dentista).write(
            {"soap_o": "Cárie no 36"})
        na_ficha = self._mensagens_da_ficha("Cárie no 36")
        self.assertEqual(na_ficha.author_id, self.dentista.partner_id)

    def test_o_medico_sem_criacao_de_contatos_emite_os_documentos(self):
        """Receita, exame (e o resultado) e atestado da consulta: o mesmo rastro na ficha, do
        médico."""
        consulta = self._consulta("em_atendimento")
        base = {"paciente_id": self.paciente.id, "profissional_id": self.prof.id,
                "consulta_id": consulta.id, "company_id": self.empresa.id}
        como_medico = self.env(user=self.medico)
        receita = como_medico["gz.clinica.prescricao"].create(dict(base, item_ids=[
            (0, 0, {"medicamento": "Amoxicilina 500 mg"})]))
        exame = como_medico["gz.clinica.exame"].create(dict(base, tipo_exame="Hemograma"))
        exame.write({"resultado_texto": "Sem alterações"})
        exame.action_confirmar_resultado()
        como_medico["gz.clinica.atestado"].create(dict(
            base, tipo="comparecimento", data_emissao=fields.Date.today()))
        for trecho in ("Prescrição emitida", "Exame solicitado", "Resultado disponível",
                       "Atestado emitido"):
            with self.subTest(trecho=trecho):
                msg = self._mensagens_da_ficha(trecho)
                self.assertEqual(len(msg), 1)
                self.assertEqual(msg.author_id, self.medico.partner_id)
                self.assertTrue(msg.gz_clinico)
        self.assertEqual(receita.item_ids.medicamento, "Amoxicilina 500 mg")

    def test_o_dentista_sem_criacao_de_contatos_registra_odontograma_e_plano(self):
        prof = self.env["hr.employee"].create({
            "name": "Dra. Dentista Odonto FI1", "is_profissional_saude": True,
            "tipo_profissional": "dentista", "company_id": self.empresa.id,
            "user_id": self.dentista.id})
        consulta = self.Consulta.with_context(gz_recompute_interno=marca_do_servidor()).create({
            "paciente_id": self.paciente.id, "profissional_id": prof.id,
            "data_hora": fields.Datetime.now() - timedelta(hours=4), "company_id": self.empresa.id,
            "estado": "em_atendimento"})
        odonto = self.env["gz.clinica.odontograma"].create({
            "consulta_id": consulta.id, "paciente_id": self.paciente.id,
            "profissional_id": prof.id, "company_id": self.empresa.id})
        odonto.action_gerar_dentes()
        dente = odonto.dente_ids.filtered(lambda d: d.numero == 36)
        dente.with_user(self.dentista).write({"condicao": "cariado"})
        msg = self._mensagens_da_ficha("Odontograma atualizado")
        self.assertEqual(len(msg), 1)
        self.assertEqual(msg.author_id, self.dentista.partner_id)
        self.assertTrue(msg.gz_clinico)
        plano = self.env(user=self.dentista)["gz.clinica.plano.tratamento"].create({
            "paciente_id": self.paciente.id, "consulta_id": consulta.id,
            "profissional_id": prof.id, "company_id": self.empresa.id,
            "linha_ids": [(0, 0, {"descricao": "Restauração", "dente_numero": 36})]})
        plano.action_apresentar()
        msg = self._mensagens_da_ficha("Plano de tratamento apresentado")
        self.assertEqual(msg.author_id, self.dentista.partner_id)

    def test_quem_nao_grava_a_consulta_continua_recusado(self):
        consulta = self._consulta("em_atendimento")
        antes = len(self._mensagens_da_ficha("Prontuário atualizado"))
        with self.assertRaises(AccessError):
            consulta.with_user(self.outro_medico).write({"soap_s": "Evolução de outro médico"})
        self.assertEqual(len(self._mensagens_da_ficha("Prontuário atualizado")), antes)
        self.assertFalse(consulta.soap_s)

    def test_o_medico_nao_ganha_escrita_na_ficha_do_paciente(self):
        """A correção não abre o contato: postar ou gravar a ficha direto continua recusado."""
        with self.assertRaises(AccessError):
            self.paciente.with_user(self.medico).write({"comment": "anotação"})
        with self.assertRaises(AccessError):
            self.paciente.with_user(self.medico).message_post(body="nota solta na ficha")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fi1")
class TestFI1PelaTela(HttpCase):
    """As duas correções da consulta pela rota do cliente web (`web_save`, `call_button`)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_validar_agenda_profissional = False

        def usuario(login, grupos):
            return new_test_user(cls.env, login=login, password=login,
                                 groups="base.group_user," + grupos,
                                 company_id=cls.empresa.id,
                                 company_ids=[(6, 0, cls.empresa.ids)])
        cls.medico = usuario("fi1_tela_medico", "gz_clinica.group_medico")
        cls.gestor = usuario("fi1_tela_gestor", "gz_clinica.group_gestor")
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Tela FI1", "is_profissional_saude": True, "tipo_profissional": "medico",
            "company_id": cls.empresa.id, "user_id": cls.medico.id})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Tela FI1", "is_paciente": True})

    def _consulta(self, estado):
        Consulta = self.env["gz.clinica.consulta"].with_context(
            gz_recompute_interno=marca_do_servidor())
        return Consulta.create({
            "paciente_id": self.paciente.id, "profissional_id": self.prof.id,
            "data_hora": fields.Datetime.now() - timedelta(hours=3),
            "company_id": self.empresa.id, "estado": estado}).id

    def test_o_medico_salva_a_evolucao_pela_tela(self):
        cid = self._consulta("em_atendimento")
        self.authenticate(self.medico.login, self.medico.login)
        self.make_jsonrpc_request("/web/dataset/call_kw/gz.clinica.consulta/web_save", {
            "model": "gz.clinica.consulta", "method": "web_save",
            "args": [[cid], {"soap_s": "Cefaleia (pela tela)"}],
            "kwargs": {"specification": {"soap_s": {}}}})
        self.assertEqual(self.env["gz.clinica.consulta"].browse(cid).soap_s,
                         "Cefaleia (pela tela)")
        msg = self.env["mail.message"].search([
            ("model", "=", "res.partner"), ("res_id", "=", self.paciente.id),
            ("body", "ilike", "Cefaleia (pela tela)")])
        self.assertEqual(msg.author_id, self.medico.partner_id)

    def test_o_gestor_reabre_pelo_botao(self):
        cid = self._consulta("finalizada")
        self.authenticate(self.gestor.login, self.gestor.login)
        acao = self.make_jsonrpc_request("/web/dataset/call_button/gz.clinica.consulta/" + BOTAO, {
            "model": "gz.clinica.consulta", "method": BOTAO, "args": [[cid]], "kwargs": {}})
        self.assertEqual(acao["res_model"], "gz.clinica.consulta.reabrir.wizard")
        salvo = self.make_jsonrpc_request(
            "/web/dataset/call_kw/gz.clinica.consulta.reabrir.wizard/web_save", {
                "model": "gz.clinica.consulta.reabrir.wizard", "method": "web_save",
                "args": [[], {"consulta_id": cid, "motivo": "Corrigir o CID anotado errado"}],
                "kwargs": {"context": acao["context"], "specification": {}}})
        self.make_jsonrpc_request(
            "/web/dataset/call_button/gz.clinica.consulta.reabrir.wizard/action_confirmar", {
                "model": "gz.clinica.consulta.reabrir.wizard", "method": "action_confirmar",
                "args": [[salvo[0]["id"]]], "kwargs": {}})
        self.assertEqual(self.env["gz.clinica.consulta"].browse(cid).estado, "em_atendimento")

    def test_a_medica_nao_cria_o_assistente_pela_rota(self):
        cid = self._consulta("finalizada")
        self.authenticate(self.medico.login, self.medico.login)
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(
                "/web/dataset/call_kw/gz.clinica.consulta.reabrir.wizard/web_save", {
                    "model": "gz.clinica.consulta.reabrir.wizard", "method": "web_save",
                    "args": [[], {"consulta_id": cid, "motivo": "Sem permissão para reabrir"}],
                    "kwargs": {"specification": {}}})
        self.assertEqual(self.env["gz.clinica.consulta"].browse(cid).estado, "finalizada")
