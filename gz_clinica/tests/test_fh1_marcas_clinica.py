# -*- coding: utf-8 -*-
"""FH1 (20/10/2026, pacote 2010a): as outras marcas de fluxo da clínica são a SENTINELA do servidor.

A FF3c fechou a classe F2-M1 (marca de contexto forjada por RPC desliga regra) no vínculo, nos
termos e no aceite, e listou outras chaves da mesma classe, lidas sem `sudo` nem sentinela. Aqui
elas ficam como as da FF3c: o servidor marca com `with_context(chave=MARCA)`
(`gz_clinica/models/gz_marcas.py`), e quem confere exige o objeto — o JSON de uma RPC não o produz.

Cada teste MEDE quem alcança a regra com a chave forjada: o `call_kw` faz
`records.with_context(<contexto do cliente>)` com o usuário real, sem `sudo`
(`odoo/service/model.py:92-93`), que é o que `with_user(u).with_context(chave=True)` reproduz. Um
subteste por perfil da clínica (os grupos de `security/security.xml`): na tag anterior falham os
perfis que ALCANÇAVAM a regra; os que o ACL/regra de registro já barravam passam nas duas.

* `gz_expurgo_retencao` — anexo de prontuário apagado/trocado, termo de consentimento assinado
  alterado/apagado, histórico de saúde apagado, registro de acesso da API apagado;
* `gz_recompute_interno` — consulta finalizada reaberta pela gravação do estado (e depois o
  prontuário reescrito sem versão), solicitação de exame/prescrição/atestado da consulta finalizada
  alterados, agendamento no passado e na ausência do profissional;
* `gz_reabertura_autorizada` — a reabertura sem o assistente (sem motivo, sem versão);
* `gz_plano_sem_versao`, `gz_evento_sistema`, `gz_espelhando_competencia`, `gz_reajuste`,
  `gz_espelho_interno` — regra do plano com associados, histórico do contrato, histórico da UC,
  preço do convênio com famílias, cópia da consulta na agenda do profissional.
Rodar: --test-tags gz_up_fh1
"""
import base64
from datetime import date, timedelta

import pytz

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from .comum import GzClinicaTestCase, marca_do_servidor

#: perfis da clínica (`gz_clinica/security/security.xml`) — todos interno (`base.group_user`)
PERFIS = {
    "recepcao": "gz_clinica.group_recepcao",
    "enfermagem": "gz_clinica.group_enfermagem",
    "medico": "gz_clinica.group_medico",
    "dentista": "gz_clinica.group_dentista",
    "gestor": "gz_clinica.group_gestor,base.group_partner_manager",
    "configuracao": "gz_clinica.group_configuracao,gz_clinica.group_gestor",
    "admin": "base.group_system",
}
#: o que o JSON e o XML-RPC produzem numa chave — nenhum é a marca do servidor
FORMAS_DO_CLIENTE = (True, 1, "1", "True", [True], {"marca": True})
PDF = base64.b64encode(b"%PDF-1.4 laudo de teste FH1")


class _ClinicaFH1(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.empresa.gz_validar_agenda_profissional = False
        cls.u = {
            nome: new_test_user(cls.env, login="fh1_%s" % nome, name="FH1 %s" % nome.title(),
                                email="fh1_%s@exemplo.test" % nome,
                                groups="base.group_user," + grupos,
                                company_id=cls.empresa.id,
                                company_ids=[(6, 0, cls.empresa.ids)])
            for nome, grupos in PERFIS.items()}
        Emp = cls.env["hr.employee"]
        # A consulta é do médico (a regra `rule_consulta_profissional` só lhe mostra as dele).
        cls.prof = Emp.create({
            "name": "Dra. FH1", "is_profissional_saude": True, "tipo_profissional": "medico",
            "company_id": cls.empresa.id, "user_id": cls.u["medico"].id})
        cls.paciente = cls._gz_paciente("Paciente FH1")
        cls.Consulta = cls.env["gz.clinica.consulta"]

    # ── apoio ──────────────────────────────────────────────────────────
    def _quando(self, dias, hora=10):
        fuso = pytz.timezone("America/Sao_Paulo")
        dia = fields.Date.context_today(self.Consulta) + timedelta(days=dias)
        local = fuso.localize(fields.Datetime.to_datetime(dia).replace(hour=hora))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    def _consulta(self, estado="finalizada", dias=-1, **extra):
        """Uma consulta por horário (o mesmo profissional não tem duas na mesma hora)."""
        type(self).n_consulta = getattr(type(self), "n_consulta", 0) + 1
        quando = self._quando(dias, 7) + timedelta(minutes=30 * type(self).n_consulta)
        vals = {"paciente_id": self.paciente.id, "profissional_id": self.prof.id,
                "data_hora": quando, "company_id": self.empresa.id, "estado": estado}
        vals.update(extra)
        consulta = self.Consulta.with_context(gz_recompute_interno=marca_do_servidor()).create(vals)
        # O registro devolvido pelo `create` guarda o ambiente (e a marca) de quem o criou: a
        # medida usa o registro no ambiente de sempre, sem a marca do servidor.
        return self.Consulta.browse(consulta.id)

    def _barrado(self, fazer, *args):
        """`fazer()` (com a chave forjada no contexto) tem de ser recusado: UserError, AccessError
        (ACL/regra de registro) ou ValidationError — os três são `UserError` no Odoo 19. O que
        passou é desfeito (savepoint): a medida de um perfil não suja a do seguinte."""
        try:
            with self.env.cr.savepoint() as ponto:
                fazer(*args)
                self.env.flush_all()
                ponto.rollback()
        except UserError:
            self.env.invalidate_all()
            return
        self.env.invalidate_all()
        self.fail("a chave forjada abriu a regra")


# ═══════════════════════════════════════════════════════════════════════════════
# 1. gz_expurgo_retencao — o prontuário (CFM 1.821) e o registro de acesso da API
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh1")
class TestFH1ExpurgoRetencao(_ClinicaFH1):

    def _anexo(self, consulta):
        return self.env["ir.attachment"].create({
            "name": "laudo.pdf", "datas": PDF, "res_model": "gz.clinica.consulta",
            "res_id": consulta.id, "mimetype": "application/pdf"})

    def test_anexo_do_prontuario_nao_se_apaga_nem_se_troca_com_a_marca_forjada(self):
        for quem, usuario in self.u.items():
            anexo = self._anexo(self._consulta())
            forjado = anexo.with_user(usuario).with_context(gz_expurgo_retencao=True)
            with self.subTest(quem=quem, op="apagar"):
                self._barrado(forjado.unlink)
                self.assertTrue(anexo.exists(), "o anexo de prontuário fica")
            with self.subTest(quem=quem, op="substituir"):
                self._barrado(forjado.write, {"datas": base64.b64encode(b"outro laudo")})
                self.assertEqual(anexo.datas, PDF, "e não é substituído")

    def test_anexo_qualquer_forma_que_o_cliente_mande(self):
        for valor in FORMAS_DO_CLIENTE:
            with self.subTest(valor=valor):
                anexo = self._anexo(self._consulta())
                self._barrado(anexo.with_user(self.u["recepcao"]).with_context(
                    gz_expurgo_retencao=valor).unlink)
                self.assertTrue(anexo.exists())

    def test_termo_de_consentimento_assinado_nao_muda_nem_se_apaga(self):
        for quem, usuario in self.u.items():
            termo = self.env["gz.clinica.consentimento"].create({
                "paciente_id": self.paciente.id, "descricao": "Extração do dente 36",
                "estado": "assinado", "company_id": self.empresa.id})
            forjado = termo.with_user(usuario).with_context(gz_expurgo_retencao=True)
            with self.subTest(quem=quem, op="alterar"):
                self._barrado(forjado.write, {"descricao": "Clareamento"})
                self.assertEqual(termo.descricao, "Extração do dente 36")
            with self.subTest(quem=quem, op="apagar"):
                self._barrado(forjado.unlink)
                self.assertTrue(termo.exists())

    def test_historico_de_saude_nao_se_apaga(self):
        for quem, usuario in self.u.items():
            with self.subTest(quem=quem):
                doenca = self.env["gz.clinica.paciente.doenca"].create({
                    "paciente_id": self.paciente.id, "nome_doenca": "Hipertensão"})
                vacina = self.env["gz.clinica.paciente.vacina"].create({
                    "paciente_id": self.paciente.id, "nome_vacina": "Gripe",
                    "data_aplicacao": date(2026, 4, 1)})
                for registro in (doenca, vacina):
                    self._barrado(registro.with_user(usuario).with_context(
                        gz_expurgo_retencao=True).unlink)
                    self.assertTrue(registro.exists())

    def test_registro_de_acesso_da_api_nao_se_apaga(self):
        Auditoria = self.env["gz.clinica.api.auditoria"]
        for quem, usuario in self.u.items():
            with self.subTest(quem=quem):
                registro = Auditoria.gz_registrar(
                    self.paciente, None, "/api/v1/clinica/perfil", "GET", 200)
                self._barrado(registro.with_user(usuario).with_context(
                    gz_expurgo_retencao=True).unlink)
                self.assertTrue(registro.exists())

    # ── guardas: o expurgo do servidor continua ──────────────────────
    def test_o_expurgo_do_servidor_continua(self):
        Auditoria = self.env["gz.clinica.api.auditoria"]
        velho = Auditoria.gz_registrar(self.paciente, None, "/api/v1/x", "GET", 200)
        novo = Auditoria.gz_registrar(self.paciente, None, "/api/v1/y", "GET", 200)
        self.env.cr.execute(
            "UPDATE gz_clinica_api_auditoria SET create_date = now() at time zone 'utc'"
            " - interval '5000 days' WHERE id = %s", (velho.id,))
        self.env.invalidate_all()
        Auditoria._cron_gz_limpar()
        self.assertFalse(velho.exists(), "a rotina de retenção apaga o que venceu")
        self.assertTrue(novo.exists())
        # A válvula do servidor (a sentinela) segue abrindo o anexo e o termo.
        anexo = self._anexo(self._consulta())
        anexo.with_context(gz_expurgo_retencao=marca_do_servidor()).unlink()
        self.assertFalse(anexo.exists())
        termo = self.env["gz.clinica.consentimento"].create({
            "paciente_id": self.paciente.id, "descricao": "Termo", "estado": "assinado"})
        termo.with_context(gz_expurgo_retencao=marca_do_servidor()).unlink()
        self.assertFalse(termo.exists())


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh1")
class TestFH1ExpurgoPelaRotaDoCliente(HttpCase):
    """O caso de verdade: a recepção apaga o laudo pela `/web/dataset/call_kw` com a chave no
    `context` do JSON."""

    def test_recepcao_nao_apaga_o_laudo_pela_rpc(self):
        empresa = self.env.company
        recepcao = new_test_user(self.env, login="fh1_rpc_recepcao",
                                 groups="base.group_user,gz_clinica.group_recepcao",
                                 company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
        prof = self.env["hr.employee"].create({
            "name": "Dr. RPC FH1", "is_profissional_saude": True, "company_id": empresa.id})
        paciente = self.env["res.partner"].create({"name": "Paciente RPC FH1", "is_paciente": True})
        consulta = self.env["gz.clinica.consulta"].with_context(
            gz_recompute_interno=marca_do_servidor()).create({
                "paciente_id": paciente.id, "profissional_id": prof.id, "company_id": empresa.id,
                "data_hora": fields.Datetime.now() - timedelta(days=1), "estado": "finalizada"})
        anexo = self.env["ir.attachment"].create({
            "name": "laudo.pdf", "datas": PDF, "res_model": "gz.clinica.consulta",
            "res_id": consulta.id, "mimetype": "application/pdf"})
        self.env.flush_all()
        self.authenticate(recepcao.login, recepcao.login)
        with self.assertRaises(JsonRpcException) as erro:
            self.make_jsonrpc_request("/web/dataset/call_kw/ir.attachment/unlink", {
                "model": "ir.attachment", "method": "unlink", "args": [anexo.ids],
                "kwargs": {"context": {"gz_expurgo_retencao": True,
                                       "allowed_company_ids": empresa.ids}}})
        # A regra do prontuário (UserError), não o ACL (AccessError): a recepção alcança o anexo.
        self.assertEqual(str(erro.exception), "odoo.exceptions.UserError")
        self.env.invalidate_all()
        self.assertTrue(anexo.exists(), "o laudo continua no prontuário")


# ═══════════════════════════════════════════════════════════════════════════════
# 2. gz_recompute_interno e 3. gz_reabertura_autorizada — a consulta finalizada e a agenda
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh1")
class TestFH1ConsultaFinalizada(_ClinicaFH1):

    def _nao_reabre(self, chave):
        for quem, usuario in self.u.items():
            with self.subTest(quem=quem, chave=chave):
                consulta = self._consulta()
                forjada = consulta.with_user(usuario).with_context(**{chave: True})
                self._barrado(forjada.write, {"estado": "em_atendimento"})
                consulta.invalidate_recordset()
                self.assertEqual(consulta.estado, "finalizada")
                self.assertFalse(consulta.gz_reabertura_ids, "nenhuma reabertura sem o assistente")

    def test_recompute_interno_forjado_nao_reabre_a_consulta(self):
        self._nao_reabre("gz_recompute_interno")

    def test_reabertura_autorizada_forjada_nao_reabre_a_consulta(self):
        self._nao_reabre("gz_reabertura_autorizada")

    def test_reaberta_por_fora_o_prontuario_era_reescrito_sem_versao(self):
        """O dano completo, pelo médico da consulta: reabrir pela gravação do estado e reescrever a
        evolução — sem motivo e sem a versão anterior."""
        consulta = self._consulta(soap_s="Dor lombar há 3 dias")
        medico = consulta.with_user(self.u["medico"])
        self._barrado(medico.with_context(gz_recompute_interno=True).write,
                      {"estado": "em_atendimento"})
        self._barrado(medico.with_context(gz_recompute_interno=True).write,
                      {"soap_s": "Sem queixas"})
        consulta.invalidate_recordset()
        self.assertEqual((consulta.estado, consulta.soap_s), ("finalizada", "Dor lombar há 3 dias"))
        self.assertFalse(consulta.gz_versao_ids)

    def test_documentos_da_consulta_finalizada_nao_mudam(self):
        for quem, usuario in self.u.items():
            with self.subTest(quem=quem):
                consulta = self._consulta()
                base = {"paciente_id": self.paciente.id, "profissional_id": self.prof.id,
                        "consulta_id": consulta.id, "company_id": self.empresa.id}
                exame = self.env["gz.clinica.exame"].create(dict(base, tipo_exame="Hemograma"))
                receita = self.env["gz.clinica.prescricao"].create(dict(base, item_ids=[
                    (0, 0, {"medicamento": "Dipirona 500 mg"})]))
                atestado = self.env["gz.clinica.atestado"].create(dict(
                    base, tipo="comparecimento", data_emissao=fields.Date.today()))
                for registro, vals in ((exame, {"tipo_exame": "Raio-X"}),
                                       (receita, {"observacoes": "trocada"}),
                                       (receita.item_ids, {"medicamento": "Morfina"}),
                                       (atestado, {"dias_afastamento": 15})):
                    with self.subTest(quem=quem, documento=registro._name):
                        self._barrado(registro.with_user(usuario).with_context(
                            gz_recompute_interno=True).write, vals)
                self.assertEqual(exame.tipo_exame, "Hemograma")
                self.assertEqual(receita.item_ids.medicamento, "Dipirona 500 mg")
                self.assertNotEqual(atestado.dias_afastamento, 15)

    def test_agendar_no_passado_e_na_ausencia(self):
        self.env["gz.clinica.profissional.ausencia"].create({
            "profissional_id": self.prof.id, "motivo": "ferias", "dia_inteiro": True,
            "data_inicio": fields.Date.context_today(self.Consulta) + timedelta(days=2),
            "data_fim": fields.Date.context_today(self.Consulta) + timedelta(days=4)})
        for quem, usuario in self.u.items():
            for dias, regra in ((-3, "no passado"), (3, "na ausência")):
                with self.subTest(quem=quem, regra=regra):
                    Consulta = self.Consulta.with_user(usuario).with_context(
                        gz_recompute_interno=True)
                    self._barrado(Consulta.create, {
                        "paciente_id": self.paciente.id, "profissional_id": self.prof.id,
                        "data_hora": self._quando(dias), "company_id": self.empresa.id})

    # ── guardas: os caminhos do servidor ──────────────────────────────
    def test_o_assistente_de_reabertura_continua(self):
        consulta = self._consulta(soap_s="Evolução original")
        self.env["gz.clinica.consulta.reabrir.wizard"].with_user(self.u["gestor"]).create({
            "consulta_id": consulta.id,
            "motivo": "Evolução registrada no paciente errado"}).action_confirmar()
        self.assertEqual(consulta.estado, "em_atendimento")
        self.assertEqual(len(consulta.gz_reabertura_ids), 1)
        self.assertIn("Evolução original", consulta.gz_versao_ids.conteudo)

    def test_a_ausencia_registrada_depois_cancela_pela_clinica(self):
        """`_gz_cancelar_pela_clinica` (operação diária) passa pela regra da data passada com a
        marca do servidor."""
        consulta = self._consulta(estado="agendada", dias=-1)
        consulta._gz_cancelar_pela_clinica("Dra. FH1 ausente")
        self.assertEqual(consulta.estado, "cancelada")


# ═══════════════════════════════════════════════════════════════════════════════
# 4. plano, histórico do contrato, UC, reajuste, cópia na agenda
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh1")
class TestFH1ConvenioEAgenda(_ClinicaFH1):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa FH1", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família FH1", "convenio_id": cls.convenio.id, "vigencia_inicio": "2020-01-01",
            "permanencia_meses": 12, "trocas_max": 1, "trocas_periodo_meses": 12})
        cls.titular = cls._gz_paciente("Titular FH1")
        cls.vinculo = cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-FH1"})
        assert cls.plano.vinculo_ids, "premissa: o plano tem associados"

    def test_plano_com_associados_nao_muda_com_a_marca_forjada(self):
        for quem, usuario in self.u.items():
            plano = self.plano.with_user(usuario).with_context(gz_plano_sem_versao=True)
            with self.subTest(quem=quem, op="regra do plano"):
                self._barrado(plano.write, {"trocas_max": 9})
                self.assertEqual(self.plano.trocas_max, 1)
            with self.subTest(quem=quem, op="prazo novo"):
                self._barrado(self.env["gz.clinica.plano.prazo"].with_user(usuario).with_context(
                    gz_plano_sem_versao=True).create,
                    {"plano_id": self.plano.id, "dias": 1, "aplica_todos": True})

    def test_historico_do_contrato_nao_se_altera(self):
        evento = self.vinculo.evento_ids[:1]
        self.assertTrue(evento, "premissa: a adesão está no histórico")
        for quem, usuario in self.u.items():
            with self.subTest(quem=quem):
                self._barrado(evento.with_user(usuario).with_context(
                    gz_evento_sistema=True).write, {"motivo": "reescrito"})
                self.assertNotEqual(evento.motivo, "reescrito")

    def test_competencia_da_uc_fica_no_historico(self):
        for n, (quem, usuario) in enumerate(self.u.items()):
            with self.subTest(quem=quem):
                uc = self.env["gz.clinica.uc"].create({
                    "numero": "3.111.%03d-10" % n, "cooperativa_id": self.convenio.id,
                    "competencia_remessa": "07/2026", "valor_remessa": 72.0})
                try:
                    with self.env.cr.savepoint():
                        uc.with_user(usuario).with_context(gz_espelhando_competencia=True).write(
                            {"competencia_remessa": "08/2026", "valor_remessa": 90.0})
                except UserError:
                    continue   # o perfil não grava a UC (ACL): não alcança
                self.assertIn("08/2026", uc.competencia_ids.mapped("competencia"),
                              "a competência gravada na UC entra no histórico")

    def test_preco_do_convenio_com_familias_so_pelo_reajuste(self):
        for quem, usuario in self.u.items():
            if usuario.has_group("base.group_system"):
                continue   # o administrador do sistema muda o preço à mão (regra de sempre)
            with self.subTest(quem=quem):
                self._barrado(self.convenio.with_user(usuario).with_context(
                    gz_reajuste=True).write, {"valor_mensalidade": 99.0})
                self.assertEqual(self.convenio.valor_mensalidade, 36.0)

    def test_copia_da_consulta_na_agenda_nao_se_mexe(self):
        consulta = self._consulta(estado="agendada", dias=5)
        evento = consulta.calendar_event_id
        self.assertTrue(evento, "premissa: a consulta do profissional com usuário tem cópia")
        for quem, usuario in self.u.items():
            forjado = evento.with_user(usuario).with_context(gz_espelho_interno=True)
            with self.subTest(quem=quem, op="remarcar"):
                self._barrado(forjado.write, {"start": self._quando(5, 15),
                                              "stop": self._quando(5, 16)})
                self.assertEqual(evento.sudo().start, consulta.data_hora)
            with self.subTest(quem=quem, op="apagar"):
                self._barrado(forjado.unlink)
                self.assertTrue(evento.exists())

    # ── guardas ──────────────────────────────────────────────────────
    def test_o_sistema_continua_espelhando_e_reajustando(self):
        uc = self.env["gz.clinica.uc"].create({
            "numero": "3.222.091-10", "cooperativa_id": self.convenio.id,
            "competencia_remessa": "07/2026", "valor_remessa": 72.0})
        uc.write({"competencia_remessa": "08/2026", "valor_remessa": 90.0})
        self.assertEqual(sorted(uc.competencia_ids.mapped("competencia")), ["07/2026", "08/2026"])
        self.assertEqual(uc.competencia_remessa, "08/2026")
        consulta = self._consulta(estado="agendada", dias=6)
        consulta.gz_remarcar(self._quando(7, 11))
        self.assertEqual(consulta.calendar_event_id.sudo().start, consulta.data_hora,
                         "a cópia acompanha a consulta")
