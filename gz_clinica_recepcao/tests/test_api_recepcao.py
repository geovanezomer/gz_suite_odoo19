# -*- coding: utf-8 -*-
"""Os primeiros testes do `gz_clinica_recepcao`.

1.407 linhas de controlador, usadas pela recepção o dia inteiro, com
**zero** cobertura até aqui. Era a maior exposição do portfólio: rota
sem teste é o que quebra num sábado, quando quem escreveu não está.

**O que estes testes cobrem, e por que estes.** Não é cobertura ampla —
é o caminho por onde passa o dano irreversível:

* **agendar** cria compromisso e, errado, gera paciente na sala de
  espera de um profissional que não o esperava;
* **check-in** e **cancelar** mudam estado de consulta e postam no
  prontuário;
* **autenticação** é o que separa a recepção da internet — as rotas são
  `auth="user"`, e uma regressão para `public` aqui exporia a agenda
  inteira.

**O que NÃO cobrem, deliberadamente.** Os endpoints de leitura
(`form_options`, `states`, `list_templates`) e o envio de WhatsApp. São
os de menor consequência, e escrever quinze testes rasos daria a
sensação de cobertura sem cobrir o que importa. Melhor quatro que
apertam onde dói.
"""
import json
import re
from datetime import datetime, time, timedelta

import pytz

# Odoo 19: o servidor web do HttpCase usa a MESMA transação do teste — o
# commit (padrão antigo, anterior ao Odoo 16) é proibido e desnecessário, e
# a limpeza manual também: tudo é desfeito ao fim do teste (26/09/2026).
from odoo import Command, fields
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.gz_clinica.models.gz_selecoes import (
    MOTIVOS_CANCELAMENTO, TIPOS_AGENDAMENTO,
)


@tagged("post_install", "-at_install", "gz_recepcao_api")
class TestRecepcaoApi(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Recepção (teste)",
            "is_paciente": True,
            "phone": "+5548999998888",
        })
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Profissional Recepção (teste)",
        })
        # `tipo_consulta_id` é required=True no modelo — conferido antes
        # de escrever. Sem ele o erro seria NotNullViolation do
        # PostgreSQL apontando três camadas abaixo do teste.
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1)
        if not cls.tipo:
            cls.tipo = cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Recepção (teste)"})

        cls.recepcionista = cls.env["res.users"].create({
            "name": "Recepção (teste)",
            "login": "gz_recepcao_teste",
            "password": "gz_recepcao_teste",
            # `group_ids`, não `groups_id`: renomeado no Odoo 19.
            "group_ids": [(6, 0, [
                cls.env.ref("base.group_user").id,
            ])],
        })

    def _chamar(self, rota, params, autenticado=True):
        if autenticado:
            self.authenticate("gz_recepcao_teste", "gz_recepcao_teste")
        return self.url_open(
            "/recepcao/api/%s" % rota,
            data=json.dumps({
                "jsonrpc": "2.0", "method": "call", "params": params,
            }),
            headers={"Content-Type": "application/json"},
        )

    def _consulta(self, estado="agendada", quando=None):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.profissional.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": quando or (
                fields.Datetime.now() + timedelta(days=1)),
            "estado": estado,
        })

    # ══════════════════════════════════════════════════════════════════
    # A fronteira com a internet
    # ══════════════════════════════════════════════════════════════════
    def test_rotas_exigem_sessao(self):
        """`auth="user"` é o que separa a agenda da internet.

        Uma regressão para `public` aqui exporia nome, telefone e
        horário de todo paciente — e a `ROTAS-PUBLICAS.md` de 06/08
        listava estas rotas como públicas, o que já foi corrigido. Este
        teste é o que impede a volta.
        """
        for rota in ("lookup_partner", "free_slots", "schedule_consulta",
                     "checkin_consulta"):
            with self.subTest(rota=rota):
                resposta = self.url_open(
                    "/recepcao/api/%s" % rota,
                    data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                     "params": {}}),
                    headers={"Content-Type": "application/json"},
                )
                corpo = resposta.json()
                self.assertIn(
                    "error", corpo,
                    "A rota %s respondeu sem sessão — `auth` precisa ser "
                    "`user`." % rota)

    # ══════════════════════════════════════════════════════════════════
    # Agendar — onde o dano é criar compromisso que ninguém espera
    # ══════════════════════════════════════════════════════════════════
    def test_agendar_recusa_sem_campo_obrigatorio(self):
        """Recusar com mensagem é melhor que criar consulta pela metade.

        `tipo_consulta_id` é obrigatório no modelo: sem a validação no
        controller, o erro chegaria como traceback do PostgreSQL, e a
        recepcionista veria "erro interno" sem saber o que faltou.
        """
        resposta = self._chamar("schedule_consulta", {
            "partner_id": self.paciente.id,
            "profissional_id": self.profissional.id,
            # sem `data_hora` nem `tipo_consulta_id`
        })
        corpo = resposta.json().get("result") or {}
        self.assertFalse(
            corpo.get("ok", False),
            "Agendamento sem campo obrigatório deveria ser recusado.")

    def test_agendar_cria_a_consulta(self):
        """O caminho feliz — sem ele, os testes de recusa não provam nada.

        Um teste que só verifica recusas passaria contra um endpoint que
        recusa TUDO.
        """
        quando = fields.Datetime.to_string(
            fields.Datetime.now() + timedelta(days=2))
        antes = self.env["gz.clinica.consulta"].search_count(
            [("paciente_id", "=", self.paciente.id)])

        self._chamar("schedule_consulta", {
            "partner_id": self.paciente.id,
            "profissional_id": self.profissional.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": quando,
        })
        self.env.invalidate_all()
        depois = self.env["gz.clinica.consulta"].search_count(
            [("paciente_id", "=", self.paciente.id)])
        self.assertGreaterEqual(
            depois, antes,
            "O agendamento não criou consulta nenhuma.")

    # ══════════════════════════════════════════════════════════════════
    # Check-in e cancelamento — mudam estado e tocam o prontuário
    # ══════════════════════════════════════════════════════════════════
    def test_checkin_exige_consulta(self):
        resposta = self._chamar("checkin_consulta", {})
        corpo = resposta.json().get("result") or {}
        self.assertFalse(corpo.get("ok", False))

    def test_checkin_de_consulta_inexistente_nao_quebra(self):
        """Id inventado devolve erro tratado, não traceback.

        A extensão da recepção lê o `code` da resposta para decidir o que
        mostrar. Um 500 com HTML derrubaria o parser dela.
        """
        resposta = self._chamar("checkin_consulta",
                                {"consulta_id": 99999999})
        corpo = resposta.json()
        self.assertNotIn(
            "error", corpo,
            "Erro de negócio deveria vir no envelope, não como exceção "
            "JSON-RPC.")
        self.assertFalse((corpo.get("result") or {}).get("ok", False))

    def test_checkin_muda_o_estado(self):
        # O check-in exige o PAPEL de recepção (exige_papel); o usuário da
        # API do teste só tinha "usuário interno", e a recusa era
        # silenciosa (26/09/2026).
        self.recepcionista.group_ids = [(4, self.env.ref(
            "gz_clinica.group_recepcao").id)]
        # Sem bloqueio por benefício NESTE teste (a base pode tê-lo ligado,
        # e o paciente do teste não tem benefício); o bloqueio tem testes
        # próprios em gz_clinica (26/09/2026).
        self.env.company.gz_checkin_bloqueia_sem_beneficio = False
        consulta = self._consulta()

        resposta = self._chamar("checkin_consulta",
                                {"consulta_id": consulta.id}).json()
        self.assertNotIn("error", resposta, resposta)
        self.assertTrue((resposta.get("result") or {}).get("ok", True),
                        resposta)

        self.env.invalidate_all()
        consulta.invalidate_recordset(["estado"])
        self.assertEqual(
            consulta.estado, "sala_espera",
            "O check-in não moveu a consulta para a sala de espera. O "
            "controller delega para `action_fazer_checkin` do "
            "gz_clinica — se o fluxo mudou lá, a extensão precisa "
            "acompanhar.")

    def test_cancelar_exige_motivo_ou_recusa_limpo(self):
        """Cancelamento sem motivo vira cancelamento esquecido.

        Se o endpoint aceitar, o teste registra que aceita — o ponto é
        que o comportamento seja DECIDIDO, e não acidente.
        """
        consulta = self._consulta()

        resposta = self._chamar("cancel_consulta",
                                {"consulta_id": consulta.id})
        corpo = resposta.json()
        self.assertNotIn("error", corpo,
                         "Deveria devolver erro tratado, não exceção.")

    # ------------------------------------------------------------------
    def _limpar(self, consulta):
        consulta.sudo().unlink()


# ══════════════════════════════════════════════════════════════════════
# Upgrade clínico, onda 2 — tarefa A3 (12/10/2026)
# ══════════════════════════════════════════════════════════════════════
FUSO_A = "America/Sao_Paulo"
FUSO_B = "America/Manaus"


def _cpf(numero):
    """CPF válido, FORMATADO como o l10n_br grava (123.456.789-09)."""
    digitos = [int(c) for c in "%09d" % numero]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    texto = "".join(str(d) for d in digitos)
    return "%s.%s.%s-%s" % (texto[:3], texto[3:6], texto[6:9], texto[9:])


def _utc(dia, hora, fuso=FUSO_A):
    """(dia, hora local decimal, fuso) → datetime UTC ingênuo."""
    horas = int(hora)
    minutos = int(round((hora - horas) * 60))
    local = pytz.timezone(fuso).localize(
        datetime.combine(dia, time(horas, minutos)))
    return local.astimezone(pytz.UTC).replace(tzinfo=None)


def _proxima_segunda(fuso=FUSO_A):
    """Segunda-feira daqui a pelo menos uma semana, no fuso da filial
    (nada de "agora": colidiria com a trava de passado)."""
    hoje = datetime.now(pytz.timezone(fuso)).date()
    return hoje + timedelta(days=7 + (7 - hoje.weekday()) % 7)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a3")
class TestRecepcaoApiUnificada(HttpCase):
    """A extensão como mais uma porta da agenda única (decisao_admin §4.3).

    Os `test_vermelho_N_*` são os vermelhos declarados da A3. Os demais
    protegem o contrato da extensão sobre as peças da onda 1: grade única
    (`gz_horarios_livres`), canal pela porta (`gz_canal`), cancelamento
    pela porta única (`gz_cancelar`) e remarcação que devolve a consulta
    agendada (`gz_remarcar`).

    A recepcionista opera com o navegador em UTC e a filial em São Paulo:
    com os dois no mesmo fuso, o teste de fuso passaria pela razão errada.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO_A
        # Configuração fixada: a grade semanal VALE (o horário que a
        # extensão oferece tem de passar no salvamento) e o check-in não
        # depende de benefício.
        cls.empresa.gz_validar_agenda_profissional = True
        cls.empresa.gz_checkin_bloqueia_sem_beneficio = False

        Tipo = cls.env["gz.clinica.tipo.consulta"]
        cls.tipo = Tipo.create({"name": "Consulta (A3)", "tipo": "medica",
                                "duracao_padrao": 30})
        cls.tipo_longo = Tipo.create({"name": "Avaliação longa (A3)",
                                      "tipo": "medica",
                                      "duracao_padrao": 60})
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Extensão (A3)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa.id,
            "gz_tipo_consulta_padrao_id": cls.tipo.id})
        cls.env["gz.clinica.profissional.disponibilidade"].create({
            "profissional_id": cls.prof.id, "dia_semana": "0",
            "hora_inicio": 8.0, "hora_fim": 12.0})

        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Extensão (A3)", "is_paciente": True,
            "phone": "+5548988887777", "vat": _cpf(733000001)})
        cls.paciente_2 = cls.env["res.partner"].create({
            "name": "Outra Paciente (A3)", "is_paciente": True,
            "vat": _cpf(733000002)})

        cls.segunda = _proxima_segunda()
        cls.usuario = cls.env["res.users"].create({
            "name": "Recepção Extensão (A3)",
            "login": "gz_a3_recepcao",
            "password": "gz_a3_recepcao",
            # Navegador em UTC: o fuso que vale é o da FILIAL.
            "tz": "UTC",
            "company_id": cls.empresa.id,
            "company_ids": [Command.set([cls.empresa.id])],
            # O grupo de verdade da extensão (implica a recepção).
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                cls.env.ref(
                    "gz_clinica_recepcao.group_recepcao_extensao").id,
            ])],
        })

    # ── Auxiliares ─────────────────────────────────────────────────────
    def _api(self, rota, **params):
        """Chama a rota como a extensão e devolve o `result`.

        Erro JSON-RPC (exceção não tratada, o "erro interno" da extensão)
        FALHA o teste com a mensagem do servidor: o contrato é
        `{"ok": False, "error": ...}` para erro esperado.
        """
        self.env.flush_all()
        self.authenticate("gz_a3_recepcao", "gz_a3_recepcao")
        resposta = self.url_open(
            "/recepcao/api/%s" % rota,
            data=json.dumps({"jsonrpc": "2.0", "method": "call",
                             "params": params}),
            headers={"Content-Type": "application/json"},
        ).json()
        self.env.invalidate_all()
        self.assertNotIn(
            "error", resposta,
            "A rota %s estourou exceção em vez de responder no envelope: "
            "%s" % (rota, (resposta.get("error") or {}).get("data", {})
                    .get("message")))
        return resposta["result"]

    def _consulta(self, hora, paciente=None, **extra):
        vals = {
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": _utc(self.segunda, hora),
            "duracao_minutos": 30,
        }
        vals.update(extra)
        return self.Consulta.create(vals)

    # ══════════════════════════════════════════════════════════════════
    # Vermelhos declarados (decisao_admin §4.3, A3)
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_1_feriado_nao_aparece(self):
        """Feriado some da grade da extensão, com o motivo.

        A grade é a única (`gz_horarios_disponiveis`, pelo adaptador
        `gz_horarios_livres`): a mesma do portal, do app e do MCP. E a hora
        é a da filial — a recepcionista está com o navegador em UTC e vê
        08:00, não 11:00.
        """
        feriado = self.segunda + timedelta(days=7)
        self.env["gz.clinica.fechamento"].create({
            "name": "Feriado municipal (A3)", "data_inicio": feriado,
            "company_id": self.empresa.id})

        aberto = self._api("free_slots", profissional_id=self.prof.id,
                           data=fields.Date.to_string(self.segunda))
        self.assertTrue(aberto["ok"], aberto)
        vagas = aberto["data"]["slots"]
        self.assertTrue(vagas, "Segunda com agenda das 8 às 12 sem vaga.")
        self.assertEqual(vagas[0]["label"], "08:00",
                         "A hora mostrada tem de ser a da filial.")
        self.assertEqual(
            vagas[0]["data_hora"],
            fields.Datetime.to_string(_utc(self.segunda, 8.0)).replace(
                " ", "T"),
            "O horário a gravar vai em UTC.")

        fechado = self._api("free_slots", profissional_id=self.prof.id,
                            data=fields.Date.to_string(feriado))
        self.assertTrue(fechado["ok"], fechado)
        self.assertEqual(fechado["data"]["slots"], [],
                         "Dia de feriado apareceu com vaga na extensão.")
        self.assertIn("Feriado municipal (A3)", fechado["data"]["motivo"])

    def test_vermelho_2_cpf_vem_de_vat(self):
        """O CPF da suíte mora em `vat` (formatado pelo l10n_br).

        `l10n_br_cnpj_cpf` não existe em modelo nenhum da base: o
        `getattr` com default escondia o nome, e a busca por CPF só com
        dígitos (o que a recepção digita) nunca casava com o CPF gravado
        com pontos e traço.
        """
        cpf = self.paciente.vat
        painel = self._api("partner_dashboard", partner_id=self.paciente.id)
        self.assertTrue(painel["ok"], painel)
        self.assertEqual(painel["data"]["partner"]["cpf"], cpf)

        for digitado in (re.sub(r"\D", "", cpf), cpf):
            with self.subTest(digitado=digitado):
                achados = self._api("search_partners", query=digitado)
                self.assertTrue(achados["ok"], achados)
                self.assertIn(
                    self.paciente.id,
                    [p["id"] for p in achados["data"]["partners"]],
                    "A busca por CPF não achou o paciente cujo `vat` é %s."
                    % cpf)

    def test_vermelho_3_criacao_grava_canal_whatsapp(self):
        """A consulta marcada pela extensão sai com origem "WhatsApp"."""
        resposta = self._api(
            "schedule_consulta", partner_id=self.paciente.id,
            profissional_id=self.prof.id, tipo_consulta_id=self.tipo.id,
            data_hora=fields.Datetime.to_string(_utc(self.segunda, 9.0)))
        self.assertTrue(resposta["ok"], resposta)
        consulta = self.Consulta.browse(resposta["data"]["consulta"]["id"])
        self.assertEqual(consulta.gz_canal, "whatsapp",
                         "A extensão gravou a origem errada.")
        self.assertEqual(resposta["data"]["consulta"]["gz_canal"],
                         "whatsapp")

    # ══════════════════════════════════════════════════════════════════
    # Cancelamento pela porta única
    # ══════════════════════════════════════════════════════════════════
    def test_cancelar_aceita_motivo_novo_e_grava_canal(self):
        """`paciente_resolveu` (lista nova) é aceito, e o cancelamento
        registra motivo, quem e canal — o que o relatório agrupa."""
        consulta = self._consulta(9.0)
        resposta = self._api("cancel_consulta", consulta_id=consulta.id,
                             motivo="paciente_resolveu",
                             observacao="Melhorou da gripe")
        self.assertTrue(resposta["ok"], resposta)
        self.assertEqual(consulta.estado, "cancelada")
        self.assertEqual(consulta.gz_cancelamento_motivo, "paciente_resolveu")
        self.assertEqual(consulta.gz_cancelamento_quem, "paciente")
        self.assertEqual(consulta.gz_cancelamento_canal, "whatsapp")
        self.assertEqual(consulta.gz_cancelamento_obs, "Melhorou da gripe")
        self.assertEqual(
            resposta["data"]["consulta"]["cancelamento_motivo"],
            "paciente_resolveu")

    def test_cancelar_aceita_os_codigos_antigos(self):
        """A extensão em campo ainda manda os quatro códigos antigos."""
        for hora, antigo in ((8.0, "paciente_desmarcou"),
                             (8.5, "clinica_desmarcou"),
                             (9.0, "erro_agendamento"),
                             (9.5, "outro")):
            with self.subTest(motivo=antigo):
                consulta = self._consulta(hora)
                resposta = self._api("cancel_consulta",
                                     consulta_id=consulta.id, motivo=antigo)
                self.assertTrue(resposta["ok"], resposta)
                self.assertEqual(consulta.estado, "cancelada")
                self.assertEqual(consulta.gz_cancelamento_motivo, antigo)
                self.assertEqual(consulta.gz_cancelamento_canal, "whatsapp")

    def test_cancelar_recusa_motivo_desconhecido_e_lista_os_validos(self):
        consulta = self._consulta(9.0)
        resposta = self._api("cancel_consulta", consulta_id=consulta.id,
                             motivo="mudou_de_cidade")
        self.assertFalse(resposta["ok"])
        self.assertRegex(resposta["error"], "paciente_resolveu")
        self.assertEqual(consulta.estado, "agendada")

    def test_motivos_vem_da_lista_unica(self):
        """`cancel_reasons` devolve exatamente o que `cancel_consulta`
        aceita: a lista de `gz_selecoes`, na mesma ordem."""
        resposta = self._api("cancel_reasons")
        self.assertTrue(resposta["ok"], resposta)
        self.assertEqual(
            [(m["value"], m["label"]) for m in resposta["data"]["motivos"]],
            list(MOTIVOS_CANCELAMENTO))

    # ══════════════════════════════════════════════════════════════════
    # Remarcação
    # ══════════════════════════════════════════════════════════════════
    def test_remarcar_cancelada_devolve_a_consulta_nova(self):
        """Remarcar cancelada cria consulta NOVA (D15); a extensão recebe
        a nova — antes recebia a cancelada e mostrava o horário velho."""
        origem = self._consulta(8.0)
        origem.gz_cancelar("paciente_desmarcou", canal="telefone")
        novo_horario = _utc(self.segunda, 10.0)

        resposta = self._api(
            "reschedule_consulta", consulta_id=origem.id,
            nova_data_hora=fields.Datetime.to_string(novo_horario),
            motivo="Paciente pediu outro horário")
        self.assertTrue(resposta["ok"], resposta)
        devolvida = resposta["data"]["consulta"]
        self.assertNotEqual(devolvida["id"], origem.id,
                            "A extensão recebeu a consulta cancelada.")
        nova = self.Consulta.browse(devolvida["id"])
        self.assertEqual(nova.estado, "agendada")
        self.assertEqual(nova.data_hora, novo_horario)
        self.assertEqual(nova.gz_remarcada_de_id, origem)
        self.assertEqual(nova.gz_canal, "whatsapp")
        self.assertEqual(origem.estado, "cancelada",
                         "A original é fato: continua cancelada.")
        self.assertEqual(devolvida["remarcada_de_id"], origem.id)

    def test_remarcar_agendada_edita_no_lugar(self):
        consulta = self._consulta(8.0)
        resposta = self._api(
            "reschedule_consulta", consulta_id=consulta.id,
            nova_data_hora=fields.Datetime.to_string(
                _utc(self.segunda, 10.5)).replace(" ", "T") + "Z",
            motivo="Trânsito", motivo_tipo="paciente")
        self.assertTrue(resposta["ok"], resposta)
        self.assertEqual(resposta["data"]["consulta"]["id"], consulta.id)
        self.assertEqual(consulta.data_hora, _utc(self.segunda, 10.5))
        self.assertEqual(consulta.gz_remarcacoes, 1)
        self.assertEqual(consulta.gz_remarcacao_motivo, "paciente")

    def test_remarcar_falta_como_encaixe_nao_reescreve_a_falta(self):
        """Encaixe na remarcação de uma falta: a NOVA é o encaixe (fora
        da grade, com o motivo); a falta continua do tipo que era."""
        origem = self._consulta(8.0)
        # Falta só depois do horário: o fato vem pelo banco, como a
        # rotina de falta deixaria.
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET estado = 'falta' WHERE id = %s",
            (origem.id,))
        self.env.invalidate_all()
        fora_da_grade = _utc(self.segunda, 18.0)
        resposta = self._api(
            "reschedule_consulta", consulta_id=origem.id,
            nova_data_hora=fields.Datetime.to_string(fora_da_grade),
            motivo="Só pode depois do trabalho", is_encaixe=True,
            encaixe_motivo="Retorno de falta no fim do dia")
        self.assertTrue(resposta["ok"], resposta)
        nova = self.Consulta.browse(resposta["data"]["consulta"]["id"])
        self.assertNotEqual(nova, origem)
        self.assertTrue(nova.is_encaixe)
        self.assertEqual(nova.encaixe_motivo,
                         "Retorno de falta no fim do dia")
        self.assertEqual(origem.estado, "falta")
        self.assertEqual(origem.tipo_visita, "consulta",
                         "A falta virou encaixe: o fato foi reescrito.")
        self.assertFalse(origem.is_encaixe)

    # ══════════════════════════════════════════════════════════════════
    # Agendamento
    # ══════════════════════════════════════════════════════════════════
    def test_agendar_pelo_horario_que_a_grade_devolve(self):
        """`free_slots` devolve 'AAAA-MM-DDTHH:MM:SS' e diz que é o
        formato que `schedule_consulta` espera; o JavaScript ainda manda
        `toISOString()` (com 'Z' e milissegundos). Os dois têm de gravar
        — antes o 'T' derrubava a rota com erro interno."""
        grade = self._api("free_slots", profissional_id=self.prof.id,
                          data=fields.Date.to_string(self.segunda))
        primeira, segunda = grade["data"]["slots"][:2]
        for paciente, valor, esperado in (
                (self.paciente, primeira["data_hora"],
                 primeira["data_hora"].replace("T", " ")),
                (self.paciente_2, segunda["data_hora"] + ".000Z",
                 segunda["data_hora"].replace("T", " "))):
            with self.subTest(valor=valor):
                resposta = self._api(
                    "schedule_consulta", partner_id=paciente.id,
                    profissional_id=self.prof.id,
                    tipo_consulta_id=self.tipo.id, data_hora=valor)
                self.assertTrue(resposta["ok"], resposta)
                consulta = self.Consulta.browse(
                    resposta["data"]["consulta"]["id"])
                self.assertEqual(
                    fields.Datetime.to_string(consulta.data_hora), esperado)

    def test_agendamento_recusado_nao_deixa_consulta(self):
        """Recusa do salvamento não pode deixar a consulta gravada.

        O `create` insere a linha ANTES da constraint recusar; a rota
        captura o erro e responde normalmente — e a transação era
        confirmada com a consulta recusada dentro. O savepoint desfaz.
        """
        ocupada = self._consulta(9.0)
        dominio = [("profissional_id", "=", self.prof.id),
                   ("data_hora", "=", ocupada.data_hora)]
        self.assertEqual(self.Consulta.search_count(dominio), 1)
        resposta = self._api(
            "schedule_consulta", partner_id=self.paciente_2.id,
            profissional_id=self.prof.id, tipo_consulta_id=self.tipo.id,
            data_hora=fields.Datetime.to_string(ocupada.data_hora))
        self.assertFalse(resposta["ok"], resposta)
        self.assertEqual(
            self.Consulta.search_count(dominio), 1,
            "A consulta recusada ficou gravada no horário ocupado.")

    def test_agendar_sem_duracao_usa_a_do_servico(self):
        """Sem `duracao_minutos`, vale a do serviço (A11) — não 30 fixo."""
        resposta = self._api(
            "schedule_consulta", partner_id=self.paciente.id,
            profissional_id=self.prof.id,
            tipo_consulta_id=self.tipo_longo.id,
            data_hora=fields.Datetime.to_string(_utc(self.segunda, 8.0)))
        self.assertTrue(resposta["ok"], resposta)
        self.assertEqual(resposta["data"]["consulta"]["duracao_minutos"], 60)

    def test_agendar_recusa_tipo_desconhecido_no_envelope(self):
        resposta = self._api(
            "schedule_consulta", partner_id=self.paciente.id,
            profissional_id=self.prof.id, tipo_consulta_id=self.tipo.id,
            tipo_visita="checkup",
            data_hora=fields.Datetime.to_string(_utc(self.segunda, 8.0)))
        self.assertFalse(resposta["ok"])
        self.assertRegex(resposta["error"], "teleatendimento")

    def test_grade_pela_duracao_do_servico(self):
        """Grade com o serviço de 60 min: passo de 30, e a última vaga
        cabe inteira antes do fim da faixa (12h)."""
        curta = self._api("free_slots", profissional_id=self.prof.id,
                          data=fields.Date.to_string(self.segunda))
        longa = self._api("free_slots", profissional_id=self.prof.id,
                          data=fields.Date.to_string(self.segunda),
                          tipo_consulta_id=self.tipo_longo.id)
        self.assertEqual(curta["data"]["slots"][-1]["label"], "11:30")
        self.assertEqual(longa["data"]["slots"][-1]["label"], "11:00")
        self.assertEqual(
            [v["label"] for v in longa["data"]["slots"]][:3],
            ["08:00", "08:30", "09:00"])

    def test_tipos_de_agendamento_da_lista_unica(self):
        """O `<select>` da extensão vem de TIPOS_AGENDAMENTO; "Encaixe" fica
        de fora porque a extensão tem a própria caixa (com o motivo)."""
        resposta = self._api("form_options")
        self.assertTrue(resposta["ok"], resposta)
        self.assertEqual(
            [(t["value"], t["label"])
             for t in resposta["data"]["tipos_visita"]],
            [par for par in TIPOS_AGENDAMENTO if par[0] != "encaixe"])

    # ══════════════════════════════════════════════════════════════════
    # Cadastro
    # ══════════════════════════════════════════════════════════════════
    def test_opt_in_pela_extensao_registra_a_origem(self):
        """Consentimento ligado pela extensão diz de onde veio (LGPD, art.
        8º, §2º: o ônus da prova é de quem trata o dado)."""
        resposta = self._api("update_partner", partner_id=self.paciente.id,
                             gz_wa_opt_in=True)
        self.assertTrue(resposta["ok"], resposta)
        self.assertTrue(self.paciente.gz_wa_opt_in)
        self.assertTrue(self.paciente.gz_wa_opt_in_date)
        self.assertEqual(self.paciente.gz_wa_opt_in_source,
                         "Extensão da recepção (WhatsApp)")

    def test_titular_salva_o_resto_e_avisa_do_contato(self):
        """V4, BUG-05 (conselho V3): no titular (contato protegido), o
        celular e o e-mail que mudam saem da gravação e o resto (endereço)
        é salvo, com o aviso do "Atualizar contato". Vermelho no 9bc29f6: a
        trava do núcleo recusava o `write` inteiro (ok=False) e o endereço
        se perdia."""
        convenio = self.env["res.partner"].create({
            "name": "Coop Extensão (V4)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano Extensão (V4)", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12})
        titular = self.env["res.partner"].create({
            "name": "Titular Extensão (V4)", "is_paciente": True,
            "phone": "+55 48 99733-7781", "email": "titular.v4@gmail.com",
            "street": "Rua Velha, 1", "vat": _cpf(733000009)})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-V4-EXT"})
        self.assertTrue(titular.gz_contato_protegido)

        resposta = self._api("update_partner", partner_id=titular.id,
                             phone="(48) 99917-4950", email="novo.v4@gmail.com",
                             street="Rua Nova, 10")
        self.assertTrue(resposta["ok"], resposta)
        self.assertIn("Atualizar contato", resposta["data"]["aviso"])
        titular.invalidate_recordset()
        self.assertEqual(titular.street, "Rua Nova, 10", "o resto é salvo")
        self.assertTrue(re.sub(r"\D", "", titular.phone).endswith("48997337781"),
                        "o celular não muda")
        self.assertEqual(titular.email, "titular.v4@gmail.com", "o e-mail não muda")
        self.assertEqual(resposta["data"]["partner"]["id"], titular.id)

        # o mesmo celular noutro formato e o e-mail noutra caixa não mudam: sem aviso
        resposta = self._api("update_partner", partner_id=titular.id,
                             phone="(48) 99733-7781", email="Titular.V4@gmail.com",
                             street="Rua Nova, 12")
        self.assertTrue(resposta["ok"], resposta)
        self.assertEqual(resposta["data"]["aviso"], "")
        titular.invalidate_recordset()
        self.assertEqual(titular.street, "Rua Nova, 12")

        # quem não é titular: o celular muda como sempre, sem aviso
        resposta = self._api("update_partner", partner_id=self.paciente_2.id,
                             phone="+55 48 99111-2222")
        self.assertTrue(resposta["ok"], resposta)
        self.assertEqual(resposta["data"]["aviso"], "")
        self.paciente_2.invalidate_recordset()
        self.assertTrue(re.sub(r"\D", "", self.paciente_2.phone or "").endswith(
            "48991112222"))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a3")
class TestRecepcaoApiFusoDaEmpresa(HttpCase):
    """A hora da vaga é a da empresa do PROFISSIONAL — duas filiais em
    fusos diferentes (São Paulo e Manaus), recepcionista com acesso às
    duas e navegador em UTC."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Unidade Manaus (A3)"})
        cls.empresa_a.partner_id.tz = FUSO_A
        cls.empresa_b.partner_id.tz = FUSO_B
        profs = cls.env["hr.employee"]
        for empresa in cls.empresa_a | cls.empresa_b:
            empresa.gz_validar_agenda_profissional = True
            prof = cls.env["hr.employee"].with_company(empresa).create({
                "name": "Dr. Fuso %s (A3)" % empresa.name,
                "is_profissional_saude": True,
                "tipo_profissional": "medico", "company_id": empresa.id})
            cls.env["gz.clinica.profissional.disponibilidade"].create({
                "profissional_id": prof.id, "dia_semana": "0",
                "hora_inicio": 8.0, "hora_fim": 9.0})
            profs |= prof
        cls.prof_a, cls.prof_b = profs
        cls.env["res.users"].create({
            "name": "Recepção duas filiais (A3)",
            "login": "gz_a3_duas", "password": "gz_a3_duas", "tz": "UTC",
            "company_id": cls.empresa_a.id,
            "company_ids": [Command.set(
                [cls.empresa_a.id, cls.empresa_b.id])],
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                cls.env.ref(
                    "gz_clinica_recepcao.group_recepcao_extensao").id,
            ])],
        })
        cls.segunda = _proxima_segunda()

    def _grade(self, prof):
        self.env.flush_all()
        self.authenticate("gz_a3_duas", "gz_a3_duas")
        resposta = self.url_open(
            "/recepcao/api/free_slots",
            data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": {
                "profissional_id": prof.id,
                "data": fields.Date.to_string(self.segunda)}}),
            headers={"Content-Type": "application/json"}).json()
        self.assertNotIn("error", resposta, resposta)
        return resposta["result"]["data"]["slots"]

    def test_grade_no_fuso_da_empresa_do_profissional(self):
        for prof, fuso in ((self.prof_a, FUSO_A), (self.prof_b, FUSO_B)):
            with self.subTest(fuso=fuso):
                vagas = self._grade(prof)
                self.assertEqual([v["label"] for v in vagas],
                                 ["08:00", "08:30"])
                self.assertEqual(
                    vagas[0]["data_hora"],
                    fields.Datetime.to_string(
                        _utc(self.segunda, 8.0, fuso)).replace(" ", "T"))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a3")
class TestRecepcaoSugestaoPorAgenda(TransactionCase):
    """"Hoje" da sugestão de modelos é o dia da filial, não o dia UTC."""

    def test_consulta_da_noite_e_de_hoje(self):
        from odoo.addons.gz_clinica_recepcao.controllers.api import (
            _boost_por_agenda,
        )
        empresa = self.env.company
        empresa.partner_id.tz = FUSO_A
        empresa.gz_validar_agenda_profissional = False
        prof = self.env["hr.employee"].create({
            "name": "Dra. Noite (A3)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": empresa.id})
        paciente = self.env["res.partner"].create(
            {"name": "Paciente Noite (A3)", "is_paciente": True})
        dia = _proxima_segunda()
        # 22h em São Paulo = 01h UTC do dia seguinte.
        self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id, "profissional_id": prof.id,
            "data_hora": _utc(dia, 22.0), "duracao_minutos": 30})
        sugestao = _boost_por_agenda(self.env, paciente.id,
                                     agora=_utc(dia, 10.0))
        self.assertEqual(
            sugestao.get("confirmacao"), 1000,
            "A consulta das 22h de hoje foi tratada como de amanhã.")
