# -*- coding: utf-8 -*-
"""Portal do paciente: agendar, remarcar, cancelar e confirmar (tarefa A1).

Rotas de verdade (`HttpCase`), com um usuário do portal titular de uma
família (dependente com vínculo ATIVO) e duas filiais — o profissional da
filial B atende quem entrou pela filial A.

Os quatro vermelhos da decisão (decisao_admin §4.3, A1):

1. `/my/agendar` com vaga: o HTML tem o botão com a `hora_local` e o
   formulário manda `inicio` (o template percorria `dia.get('vagas')` sobre
   a lista PLANA de `gz_horarios_disponiveis`: nenhum botão aparecia);
2. o titular agenda para o dependente pelo formulário → `paciente_id` =
   dependente (o link do dependente não levava o id e o formulário não o
   mandava: a consulta saía no nome do titular);
3. cancelar pelo portal grava motivo (código), quem = paciente e canal
   portal; "Quero outra data" leva a remarcar em vez de cancelar;
4. confirmar pelo portal aparece em `gz_confirmada` (o selo único), não no
   antigo `gz_confirmada_paciente`.

Rodar: --test-tags gz_up_a1
"""
from datetime import timedelta

import lxml.html

from odoo import fields
from odoo.tests import HttpCase, tagged


def _cpf(numero):
    """CPF válido a partir de 9 dígitos (fixtures de família COM CPF)."""
    digitos = [int(c) for c in "%09d" % numero]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    texto = "".join(str(d) for d in digitos)
    return "%s.%s.%s-%s" % (texto[:3], texto[3:6], texto[6:9], texto[9:])


class PortalPacienteFixture:
    """Base comum dos testes de rota do portal (A1). NÃO é TestCase: o
    carregador do Odoo 19 só coleta métodos declarados na própria classe
    (`odoo/tests/loader.py`), então cada classe de teste declara os seus e
    herda daqui só a montagem."""

    SENHA = "gz_a1_portal_senha"

    @classmethod
    def _gz_montar_portal(cls, sufixo):
        env = cls.env
        cls.Consulta = env["gz.clinica.consulta"]
        cls.empresa = env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        regras = {
            "gz_validar_agenda_profissional": False,
            "gz_portal_horas_cancelamento": 24,
            "gz_portal_horas_reagendamento": 24,
            "gz_portal_max_reagendamentos": 2,
            "gz_portal_dias_antecedencia_min": 2,
            "gz_portal_dias_antecedencia_max": 90,
        }
        cls.empresa.write(dict(regras, street="Rua da Matriz, 10",
                               city="Cocal do Sul"))
        cls.filial_b = env["res.company"].create({
            "name": "Filial Beira-Mar (A1 %s)" % sufixo,
            "street": "Av. Beira-Mar, 500", "city": "Criciúma"})
        cls.filial_b.partner_id.tz = "America/Sao_Paulo"
        cls.filial_b.write(regras)

        Employee = env["hr.employee"]
        cls.especialidade = env["gz.clinica.especialidade"].create({
            "name": "Clínica geral (A1 %s)" % sufixo})
        cls.medico_a = Employee.create({
            "name": "Dra. Ana Portal (A1 %s)" % sufixo,
            "is_profissional_saude": True, "company_id": cls.empresa.id,
            "especialidade_id": cls.especialidade.id})
        cls.medico_b = Employee.create({
            "name": "Dr. Bruno Beira-Mar (A1 %s)" % sufixo,
            "is_profissional_saude": True, "company_id": cls.filial_b.id})
        cls.medico_seg = Employee.create({
            "name": "Dr. Segunda (A1 %s)" % sufixo,
            "is_profissional_saude": True, "company_id": cls.empresa.id})
        cls.sala_b = env["gz.clinica.consultorio"].create({
            "name": "Sala 2 (A1 %s)" % sufixo, "company_id": cls.filial_b.id})
        Disp = env["gz.clinica.profissional.disponibilidade"]
        for dia in range(7):
            Disp.create({"profissional_id": cls.medico_a.id,
                         "dia_semana": str(dia), "hora_inicio": 8.0,
                         "hora_fim": 18.0})
            Disp.create({"profissional_id": cls.medico_b.id,
                         "dia_semana": str(dia), "hora_inicio": 8.0,
                         "hora_fim": 18.0, "consultorio_id": cls.sala_b.id})
        # Só às segundas: o dia "sem vaga" com motivo estrutural.
        Disp.create({"profissional_id": cls.medico_seg.id, "dia_semana": "0",
                     "hora_inicio": 8.0, "hora_fim": 12.0})

        # Família pelo VÍNCULO do convênio, com CPF.
        base = 734000000 + sufixo * 10
        cls.convenio = env["res.partner"].create({
            "name": "Cooperativa (A1 %s)" % sufixo, "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0})
        Partner = env["res.partner"]
        cls.titular = Partner.create({
            "name": "Tereza Titular (A1 %s)" % sufixo, "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(base + 1)})
        cls.dependente = Partner.create({
            "name": "Davi Dependente (A1 %s)" % sufixo, "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(base + 2)})
        cls.estranho = Partner.create({
            "name": "Ernesto Estranho (A1 %s)" % sufixo, "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(base + 3)})
        cls.filho_alheio = Partner.create({
            "name": "Fábio Filho Alheio (A1 %s)" % sufixo, "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(base + 4)})
        Vinculo = env["gz.clinica.paciente.convenio"]
        for titular, dep, uc in ((cls.titular, cls.dependente, "UC-A1-T"),
                                 (cls.estranho, cls.filho_alheio, "UC-A1-E")):
            Vinculo.create({"paciente_id": titular.id,
                            "convenio_id": cls.convenio.id,
                            "numero_identificacao": "%s%s" % (uc, sufixo)})
            Vinculo.create({"paciente_id": dep.id,
                            "convenio_id": cls.convenio.id,
                            "tipo_titularidade": "dependente",
                            "titular_id": titular.id,
                            "numero_identificacao": "%s%s" % (uc, sufixo)})

        cls.login = "gz_a1_portal_%s" % sufixo
        cls.usuario = env["res.users"].create({
            "name": cls.titular.name, "login": cls.login,
            "password": cls.SENHA, "partner_id": cls.titular.id,
            # Navegador do paciente em outro fuso: a hora mostrada tem de
            # ser a da FILIAL, não a do navegador.
            "tz": "Europe/Lisbon",
            "company_id": cls.empresa.id,
            "company_ids": [(6, 0, cls.empresa.ids)],
            "group_ids": [(6, 0, env.ref("base.group_portal").ids)]})

    # ── utilidades ───────────────────────────────────────────────────
    def _entrar(self):
        self.authenticate(self.login, self.SENHA)

    def _dia_com_vaga(self, profissional, a_partir=3):
        """Primeiro dia (no fuso da filial) com vaga a partir de hoje+N."""
        hoje = profissional.company_id._gz_hoje()
        for offset in range(a_partir, a_partir + 21):
            dia = hoje + timedelta(days=offset)
            vagas = self.Consulta.gz_horarios_disponiveis(profissional.id, dia)
            if vagas:
                return dia, vagas
        self.fail("Nenhum dia com vaga para %s em 3 semanas" % profissional.name)

    def _proximo_dia_semana(self, dia_semana, a_partir=3):
        hoje = self.empresa._gz_hoje() + timedelta(days=a_partir)
        return hoje + timedelta(days=(dia_semana - hoje.weekday()) % 7)

    def _consulta(self, paciente, profissional=None, a_partir=4):
        profissional = profissional or self.medico_a
        _dia, vagas = self._dia_com_vaga(profissional, a_partir)
        return self.Consulta.create({
            "paciente_id": paciente.id, "profissional_id": profissional.id,
            "data_hora": vagas[2]["inicio"], "estado": "agendada",
            "company_id": profissional.company_id.id})

    @staticmethod
    def _formularios(html, acao):
        """Campos de cada `<form action=acao>` da página, com o rótulo do
        botão em `_rotulo`."""
        doc = lxml.html.fromstring(html)
        achados = []
        for form in doc.xpath("//form[@action=$acao]", acao=acao):
            campos = {i.get("name"): i.get("value") or ""
                      for i in form.xpath(".//input[@name]")
                      if i.get("type") not in ("radio", "checkbox")}
            botoes = form.xpath(".//button")
            campos["_rotulo"] = " ".join(
                botoes[0].text_content().split()) if botoes else ""
            campos["_opcoes"] = {
                o.get("value"): " ".join(o.text_content().split())
                for o in form.xpath(".//select[@name='motivo']/option")}
            achados.append(campos)
        return achados

    @staticmethod
    def _postar(campos):
        return {k: v for k, v in campos.items() if not k.startswith("_")}

    def _csrf(self):
        """Token CSRF da sessão (a página de dependentes tem formulário POST)."""
        pagina = self.url_open("/my/dependentes")
        tokens = lxml.html.fromstring(pagina.text).xpath(
            "//input[@name='csrf_token']/@value")
        self.assertTrue(tokens, "Página sem token CSRF (status %s)" % pagina.status_code)
        return tokens[0]


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a1")
class TestPortalAgendar(PortalPacienteFixture, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._gz_montar_portal(1)

    # ── Vermelho 1: a grade aparece ──────────────────────────────────
    def test_vermelho_1_agendar_mostra_os_horarios_livres(self):
        dia, vagas = self._dia_com_vaga(self.medico_a)
        self._entrar()
        resposta = self.url_open("/my/agendar?profissional_id=%s&data=%s" % (
            self.medico_a.id, dia))
        self.assertEqual(resposta.status_code, 200)
        botoes = self._formularios(resposta.text, "/my/agendar/confirmar")
        self.assertEqual(
            len(botoes), len(vagas),
            "Um botão por vaga da grade única (lista plana).")
        self.assertEqual(botoes[0]["data_hora"], vagas[0]["inicio"],
                         "O formulário manda o início em UTC, para gravar.")
        self.assertEqual(botoes[0]["_rotulo"], vagas[0]["hora_local"],
                         "O botão mostra a hora LOCAL da filial.")
        self.assertEqual(botoes[0]["profissional_id"], str(self.medico_a.id))

    # ── Vermelho 2: para quem ────────────────────────────────────────
    def test_vermelho_2_titular_agenda_para_o_dependente(self):
        dia, vagas = self._dia_com_vaga(self.medico_a)
        self._entrar()
        # O link do dependente leva o id dele.
        lista = self.url_open("/my/dependentes")
        self.assertEqual(lista.status_code, 200)
        self.assertIn("/my/agendar?paciente_id=%s" % self.dependente.id,
                      lista.text)
        resposta = self.url_open(
            "/my/agendar?paciente_id=%s&profissional_id=%s&data=%s" % (
                self.dependente.id, self.medico_a.id, dia))
        self.assertEqual(resposta.status_code, 200)
        doc = lxml.html.fromstring(resposta.text)
        selecionado = doc.xpath(
            "//select[@name='paciente_id']/option[@selected]/@value")
        self.assertEqual(selecionado, [str(self.dependente.id)],
                         "O seletor \"para quem\" mostra o dependente.")
        opcoes = set(doc.xpath("//select[@name='paciente_id']/option/@value"))
        self.assertEqual(opcoes, {str(self.titular.id), str(self.dependente.id)},
                         "Titular e dependentes — ninguém mais.")
        botoes = self._formularios(resposta.text, "/my/agendar/confirmar")
        self.assertTrue(botoes, "Sem botão de vaga.")
        self.assertEqual(botoes[0]["paciente_id"], str(self.dependente.id))

        confirmado = self.url_open("/my/agendar/confirmar",
                                   data=self._postar(botoes[0]))
        consulta = self.Consulta.search(
            [("paciente_id", "=", self.dependente.id)])
        self.assertEqual(len(consulta), 1, "A consulta é do DEPENDENTE.")
        self.assertFalse(self.Consulta.search_count(
            [("paciente_id", "=", self.titular.id)]),
            "Nada no nome do titular.")
        self.assertEqual(consulta.data_hora,
                         fields.Datetime.to_datetime(vagas[0]["inicio"]))
        self.assertTrue(confirmado.url.endswith("/my/consulta/%s" % consulta.id),
                        confirmado.url)

    def test_consulta_do_portal_sai_com_canal_empresa_e_sala_da_vaga(self):
        """A empresa vem do PROFISSIONAL (filial B), não da do usuário do
        portal (filial A); o canal é portal; a sala é a da vaga oferecida."""
        dia, vagas = self._dia_com_vaga(self.medico_b)
        self._entrar()
        resposta = self.url_open("/my/agendar?profissional_id=%s&data=%s" % (
            self.medico_b.id, dia))
        botoes = self._formularios(resposta.text, "/my/agendar/confirmar")
        self.assertTrue(botoes)
        self.url_open("/my/agendar/confirmar", data=self._postar(botoes[1]))
        consulta = self.Consulta.search([("paciente_id", "=", self.titular.id)])
        self.assertEqual(len(consulta), 1)
        self.assertEqual(consulta.company_id, self.filial_b)
        self.assertEqual(consulta.gz_canal, "portal")
        self.assertEqual(consulta.consultorio_id, self.sala_b)
        self.assertEqual(consulta.data_hora,
                         fields.Datetime.to_datetime(vagas[1]["inicio"]))

    def test_profissionais_agrupados_por_unidade_com_especialidade(self):
        self._entrar()
        resposta = self.url_open("/my/agendar")
        doc = lxml.html.fromstring(resposta.text)
        grupos = {
            g.get("label"): {o.get("value") for o in g.xpath("./option")}
            for g in doc.xpath("//select[@name='profissional_id']/optgroup")}
        self.assertIn(self.filial_b.name, grupos)
        self.assertIn(str(self.medico_b.id), grupos[self.filial_b.name])
        self.assertIn(str(self.medico_a.id), grupos[self.empresa.name])
        self.assertNotIn(str(self.medico_b.id), grupos[self.empresa.name])
        self.assertIn("Clínica geral (A1 1)", resposta.text,
                      "A especialidade aparece ao lado do nome.")

    def test_dia_sem_vaga_mostra_nenhuma_vaga_e_o_motivo(self):
        terca = self._proximo_dia_semana(1)
        self._entrar()
        resposta = self.url_open("/my/agendar?profissional_id=%s&data=%s" % (
            self.medico_seg.id, terca))
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(self._formularios(resposta.text, "/my/agendar/confirmar"))
        self.assertIn("Nenhuma vaga", resposta.text)
        self.assertIn("não atende neste dia da semana", resposta.text,
                      "O motivo vem de `_gz_motivo_sem_vaga`.")

    def test_horario_fora_da_grade_e_recusado(self):
        """O portal só grava horário que a grade OFERECEU: um POST com outra
        hora (ou com a vaga já tomada) não vira consulta."""
        _dia, vagas = self._dia_com_vaga(self.medico_a)
        self._entrar()
        csrf = self._csrf()
        torto = fields.Datetime.to_string(
            fields.Datetime.to_datetime(vagas[0]["inicio"]) + timedelta(minutes=7))
        resposta = self.url_open("/my/agendar/confirmar", data={
            "csrf_token": csrf, "profissional_id": self.medico_a.id,
            "paciente_id": self.titular.id, "data_hora": torto})
        self.assertIn("não está mais livre", resposta.text)
        self.assertFalse(self.Consulta.search_count(
            [("paciente_id", "=", self.titular.id)]))

        # A vaga foi tomada entre ver a lista e confirmar.
        self.Consulta.create({
            "paciente_id": self.estranho.id, "profissional_id": self.medico_a.id,
            "data_hora": vagas[0]["inicio"], "company_id": self.empresa.id})
        resposta = self.url_open("/my/agendar/confirmar", data={
            "csrf_token": csrf, "profissional_id": self.medico_a.id,
            "paciente_id": self.titular.id, "data_hora": vagas[0]["inicio"]})
        self.assertIn("não está mais livre", resposta.text)
        self.assertFalse(self.Consulta.search_count(
            [("paciente_id", "=", self.titular.id)]))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a1")
class TestPortalConsulta(PortalPacienteFixture, HttpCase):
    """Tela da consulta: endereço, confirmar, cancelar e remarcar."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._gz_montar_portal(2)
        cls.empresa.gz_agenda_links_paciente = True
        cls.filial_b.gz_agenda_links_paciente = True

    def test_detalhe_mostra_unidade_endereco_e_hora_da_filial(self):
        consulta = self._consulta(self.titular, self.medico_b)
        self._entrar()
        resposta = self.url_open("/my/consulta/%s" % consulta.id)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Av. Beira-Mar, 500", resposta.text,
                      "Endereço da unidade (`endereco_consultorio_display`).")
        self.assertIn(self.filial_b.name, resposta.text)
        local = consulta._gz_local(consulta.data_hora)
        self.assertIn(local.strftime("%d/%m/%Y %H:%M"), resposta.text,
                      "Hora no relógio da FILIAL, não no do navegador.")
        # A âncora da T7 continua aplicada (botões "Salvar na minha agenda").
        self.assertIn("o_gz_agenda_links", resposta.text)

    # ── Vermelho 4: confirmação única ────────────────────────────────
    def test_vermelho_4_confirmar_pelo_portal_grava_o_selo_unico(self):
        consulta = self._consulta(self.titular)
        self._entrar()
        pagina = self.url_open("/my/consulta/%s" % consulta.id)
        acao = "/my/consulta/%s/confirmar" % consulta.id
        formularios = self._formularios(pagina.text, acao)
        self.assertTrue(formularios, "Botão \"Confirmar presença\" ausente.")
        self.url_open(acao, data=self._postar(formularios[0]))
        consulta.invalidate_recordset()
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        self.assertEqual(consulta.gz_confirmada_canal, "portal")
        self.assertTrue(consulta.gz_confirmada_em)
        depois = self.url_open("/my/consulta/%s" % consulta.id)
        self.assertIn("Presença confirmada", depois.text)
        self.assertFalse(self._formularios(depois.text, acao),
                         "Confirmada: o botão sai.")

    # ── Vermelho 3: cancelamento pela porta única ────────────────────
    def test_vermelho_3_cancelar_grava_motivo_quem_e_canal(self):
        consulta = self._consulta(self.dependente)
        self._entrar()
        pagina = self.url_open("/my/consulta/%s" % consulta.id)
        acao = "/my/consulta/%s/cancelar" % consulta.id
        formularios = self._formularios(pagina.text, acao)
        self.assertTrue(formularios)
        opcoes = formularios[0]["_opcoes"]
        self.assertEqual(
            {k for k in opcoes if k},
            {"paciente_desmarcou", "paciente_resolveu", "remarcar", "outro"},
            "Lista curta, na língua do paciente (parecer_ux §4.4).")
        self.assertEqual(opcoes["paciente_desmarcou"], "Tive um imprevisto")
        self.assertEqual(opcoes["remarcar"], "Quero outra data")
        dados = dict(self._postar(formularios[0]), motivo="paciente_resolveu",
                     observacao="Melhorei com o remédio")
        resposta = self.url_open(acao, data=dados)
        self.assertTrue(resposta.url.endswith("/my/consultas"), resposta.url)
        consulta.invalidate_recordset()
        self.assertEqual(consulta.estado, "cancelada")
        self.assertEqual(consulta.gz_cancelamento_motivo, "paciente_resolveu")
        self.assertEqual(consulta.gz_cancelamento_quem, "paciente")
        self.assertEqual(consulta.gz_cancelamento_canal, "portal")
        self.assertEqual(consulta.gz_cancelamento_obs, "Melhorei com o remédio")

    def test_quero_outra_data_leva_a_remarcar_sem_cancelar(self):
        consulta = self._consulta(self.titular)
        self._entrar()
        pagina = self.url_open("/my/consulta/%s" % consulta.id)
        acao = "/my/consulta/%s/cancelar" % consulta.id
        dados = dict(self._postar(self._formularios(pagina.text, acao)[0]),
                     motivo="remarcar")
        resposta = self.url_open(acao, data=dados)
        self.assertTrue(
            resposta.url.endswith("/my/consulta/%s/reagendar" % consulta.id),
            resposta.url)
        consulta.invalidate_recordset()
        self.assertEqual(consulta.estado, "agendada",
                         "Quem quer outra data não perde a consulta.")
        self.assertFalse(consulta.gz_cancelamento_motivo)

    def test_remarcar_mostra_as_vagas_e_remarca(self):
        consulta = self._consulta(self.titular, a_partir=6)
        consulta.gz_marcar_confirmacao("confirmada", "telefone")
        dia, vagas = self._dia_com_vaga(self.medico_a, a_partir=3)
        self._entrar()
        caminho = "/my/consulta/%s/reagendar" % consulta.id
        resposta = self.url_open("%s?data=%s" % (caminho, dia))
        self.assertEqual(resposta.status_code, 200)
        botoes = self._formularios(resposta.text, caminho + "/confirmar")
        self.assertEqual(len(botoes), len(vagas))
        self.assertEqual(botoes[0]["data_hora"], vagas[0]["inicio"])
        self.assertEqual(botoes[0]["_rotulo"], vagas[0]["hora_local"])
        final = self.url_open(caminho + "/confirmar", data=self._postar(botoes[0]))
        consulta.invalidate_recordset()
        self.assertEqual(consulta.data_hora,
                         fields.Datetime.to_datetime(vagas[0]["inicio"]))
        self.assertTrue(final.url.endswith("/my/consulta/%s" % consulta.id))
        self.assertEqual(consulta.gz_reagendamentos, 1,
                         "O limite do portal continua contando.")
        self.assertEqual(consulta.gz_remarcacoes, 1,
                         "Passa por `gz_remarcar`: a SEQUENCE do .ics sobe.")
        self.assertEqual(consulta.gz_remarcacao_motivo, "paciente")
        self.assertFalse(consulta.gz_confirmada,
                         "Confirmou o horário antigo; o novo pede nova resposta.")

    def test_remarcar_sem_vaga_mostra_o_motivo(self):
        consulta = self._consulta(self.titular)
        consulta.profissional_id = self.medico_seg
        terca = self._proximo_dia_semana(1)
        self._entrar()
        caminho = "/my/consulta/%s/reagendar" % consulta.id
        resposta = self.url_open("%s?data=%s" % (caminho, terca))
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(self._formularios(resposta.text, caminho + "/confirmar"))
        self.assertIn("Nenhuma vaga", resposta.text)
        self.assertIn("não atende neste dia da semana", resposta.text)
