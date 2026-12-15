# -*- coding: utf-8 -*-
"""Correções de tela da auditoria independente do upgrade clínico (13/10/2026).

Rodar: --test-tags gz_up_fix_telas

Vermelhos (falham na entrega auditada):

* **A-03** — o filtro "A receber" lia `fatura_id.payment_state` e dava
  AccessError ao gestor da clínica sem contabilidade (e à recepção). O
  teste do time rodava as buscas como ADMIN; aqui elas rodam como o
  gestor, em toda ação que ele abre pelo menu de Relatórios (e Contatos),
  inclusive a conferência "Executado sem regra" do repasse, quando o
  módulo está instalado — ela usa a busca padrão da linha, a mesma.
* **A-04** — "Minha produção" reaproveitava a ação do relatório, sem
  domínio: quem é médico E recepção (ou gestor) via a filial inteira.
* **A-09** — a lista de espera calculava "hoje" pelo fuso do usuário; a
  rotina, sem fuso, expirava a espera um dia antes depois das 21h.
* **A-11** — a ajuda do intervalo dos contatos dizia "Zero = volta no dia
  seguinte"; com zero o paciente continua na lista (a regra fica).

Testes de acesso com DUAS empresas (§4.0-5).
"""
from datetime import date, datetime, time, timedelta

import pytz
from freezegun import freeze_time

from odoo import fields
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from .test_relatorios_medidas import falhas_das_buscas

FUSO = "America/Sao_Paulo"

#: Raízes dos menus cujas ações o gestor abre (catálogo da rubrica C9).
RAIZES_DO_CATALOGO = ("gz_clinica.menu_relatorios",
                      "gz_clinica.menu_contatos_fazer")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fix_telas")
class TestFixTelasRelatorios(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Linha = cls.env["gz.clinica.consulta.procedimento"]
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Filial B (fix telas)"})
        cls.empresas = cls.empresa_a | cls.empresa_b
        for empresa in cls.empresas:
            empresa.partner_id.tz = FUSO
            empresa.gz_validar_agenda_profissional = False
            empresa.gz_habilitar_financeiro = True

        # Serviço SEM procedimento: a finalização não lança linha sozinha.
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta (fix telas)", "tipo": "medica"})
        produto = cls.env["product.product"].create({
            "name": "Eletro (fix telas)", "type": "service",
            "list_price": 100.0})
        cls.procedimento = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletro (fix telas)", "tipo": "medico", "valor": 100.0,
            "product_id": produto.id})

        cls.gestor = cls._usuario("gestor", "group_gestor",
                                  empresas=cls.empresas)
        cls.recepcao = cls._usuario("recep", "group_recepcao")
        cls.medico = cls._usuario("med", "group_medico")
        cls.medico_recepcao = cls._usuario(
            "medrec", "group_medico", "group_recepcao")
        cls.medico_gestor = cls._usuario(
            "medgest", "group_medico", "group_gestor")
        cls.dentista_recepcao = cls._usuario(
            "dentrec", "group_dentista", "group_recepcao")

        cls.prof_med = cls._profissional("Dr. Só Médico (fix)", cls.medico)
        cls.prof_medrec = cls._profissional(
            "Dra. Médica e Recepção (fix)", cls.medico_recepcao)
        cls.prof_medgest = cls._profissional(
            "Dr. Médico e Gestor (fix)", cls.medico_gestor)
        cls.prof_dentrec = cls._profissional(
            "Dra. Dentista e Recepção (fix)", cls.dentista_recepcao,
            tipo="dentista")
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Telas (fix)", "is_paciente": True})

    @classmethod
    def _usuario(cls, login, *grupos, empresas=None):
        empresas = empresas or cls.empresa_a
        return cls.env["res.users"].create({
            "name": "Fix telas %s" % login,
            "login": "fix_telas_%s" % login,
            "tz": FUSO,
            "company_id": empresas[:1].id,
            "company_ids": [Command.set(empresas.ids)],
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                *[cls.env.ref("gz_clinica.%s" % g).id for g in grupos],
            ])],
        })

    @classmethod
    def _profissional(cls, nome, usuario, tipo="medico"):
        return cls.env["hr.employee"].create({
            "name": nome, "is_profissional_saude": True,
            "tipo_profissional": tipo, "user_id": usuario.id,
            "company_id": cls.empresa_a.id})

    _slot = 0

    def _consulta(self, profissional, estado="finalizada"):
        type(self)._slot += 1
        return self.env["gz.clinica.consulta"].sudo().create({
            "paciente_id": self.paciente.id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": self.servico.id,
            "company_id": profissional.company_id.id,
            "data_hora": datetime(2026, 3, 2, 11) + timedelta(
                hours=type(self)._slot),
            "estado": estado,
        })

    def _linha(self, consulta, associado=40.0):
        return self.Linha.sudo().create({
            "consulta_id": consulta.id,
            "procedimento_id": self.procedimento.id,
            "valor_associado": associado,
            "valor_particular": 100.0,
            "valor_beneficio": 100.0 - associado,
            "tipo_valor": "valor_fixo" if associado else "incluido",
        })

    def _env_de(self, usuario):
        return self.env(user=usuario, context={
            "allowed_company_ids": usuario.company_ids.ids, "tz": FUSO})

    def _acoes_do_menu(self, usuario):
        """xmlids das ações (janela) que o usuário abre pelos menus do
        catálogo — só os menus que ELE vê, como na tela."""
        Menu = self.env["ir.ui.menu"]
        visiveis = Menu.with_user(usuario)._visible_menu_ids()
        raizes = [self.env.ref(x).id for x in RAIZES_DO_CATALOGO]
        acoes = []
        for menu in Menu.search([("id", "child_of", raizes)]):
            acao = menu.action
            if (menu.id in visiveis and acao
                    and acao._name == "ir.actions.act_window"
                    and acao.xml_id and acao.xml_id not in acoes):
                acoes.append(acao.xml_id)
        return acoes

    # ══════════════════════════════════════════════════════════════════
    # A-03 — "A receber" sem atravessar a fatura
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_a03_buscas_do_catalogo_como_gestor_sem_contabilidade(self):
        """Todo filtro e agrupamento das ações do menu, COMO O GESTOR.

        Na entrega auditada falha em "Procedimentos realizados" (e, com o
        repasse instalado, em "Executado sem regra"): `You are not allowed
        to access 'Journal Entry' (account.move)` no filtro "A receber".
        """
        env = self._env_de(self.gestor)
        self.assertFalse(env["account.move"].has_access("read"),
                         "premissa: o gestor da clínica não lê fatura")
        acoes = self._acoes_do_menu(self.gestor)
        self.assertIn("gz_clinica.action_rel_procedimentos", acoes)
        # Algo como 20 ações; poucas = o catálogo não foi achado.
        self.assertGreaterEqual(len(acoes), 10, acoes)
        falhas = falhas_das_buscas(env, acoes)
        self.assertFalse(falhas, "Filtro que quebra para o gestor:\n  "
                         + "\n  ".join(falhas))

    def test_vermelho_a03_recepcao_e_busca_padrao_da_linha(self):
        """A recepção também recebe o filtro (grupos do `<filter>`), e a
        busca PADRÃO da linha de procedimento (a da conferência "Executado
        sem regra", ação sem `search_view_id`) é a mesma."""
        for usuario in (self.recepcao, self.gestor):
            env = self._env_de(usuario)
            self.assertFalse(env["account.move"].has_access("read"))
            falhas = falhas_das_buscas(
                env, ["gz_clinica.action_rel_procedimentos"])
            self.assertFalse(falhas, "%s:\n  %s" % (
                usuario.login, "\n  ".join(falhas)))
            arch = env["gz.clinica.consulta.procedimento"].get_views(
                [(False, "search")])["views"]["search"]["arch"]
            self.assertIn("gz_a_receber", arch, usuario.login)
            self.assertNotIn("payment_state", arch, usuario.login)

    def test_a03_a_receber_acompanha_a_fatura(self):
        """Sem fatura: a receber. Fatura em aberto ou parcial: a receber.
        Paga: sai. Incluído (cobrado zero): nunca. E o gestor filtra."""
        consulta = self._consulta(self.prof_med, estado="em_atendimento")
        cobrada = self._linha(consulta, associado=40.0)
        incluida = self._linha(consulta, associado=0.0)
        self.assertTrue(consulta._gz_mudar_estado(
            "finalizada", {"hora_finalizacao": fields.Datetime.now()}))
        self.assertTrue(cobrada.gz_a_receber, "sem fatura")
        self.assertFalse(incluida.gz_a_receber, "cobrado zero")

        consulta.action_gerar_fatura()
        fatura = cobrada.fatura_id
        self.assertTrue(fatura)
        fatura.action_post()
        self.assertTrue(cobrada.gz_a_receber, "fatura em aberto")

        def pagar(valor=None):
            self.env["account.payment.register"].with_context(
                active_model="account.move", active_ids=fatura.ids,
            ).create({"amount": valor} if valor is not None else {}
                     )._create_payments()

        pagar(10.0)
        self.assertEqual(fatura.payment_state, "partial")
        self.assertTrue(cobrada.gz_a_receber, "pagamento parcial")

        Gestor = self.Linha.with_user(self.gestor).with_context(
            allowed_company_ids=self.empresas.ids)
        dominio = [("consulta_id", "=", consulta.id),
                   ("gz_a_receber", "=", True)]
        self.assertEqual(Gestor.search(dominio), cobrada)

        pagar()
        self.assertIn(fatura.payment_state, ("paid", "in_payment"))
        self.assertFalse(cobrada.gz_a_receber, "paga")
        self.assertFalse(Gestor.search(dominio))

    # ══════════════════════════════════════════════════════════════════
    # A-04 — "Minha produção" só do usuário, mesmo com outro papel
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_a04_minha_producao_so_do_usuario(self):
        """O menu "Minha produção", como o cliente abre: domínio da ação
        avaliado com o `uid` e a busca rodando COMO o usuário.

        Na entrega auditada, a médica que também é recepção (e o médico
        gestor) via as linhas dos colegas: a regra da equipe soma com a do
        profissional (Q5) e a ação não tinha domínio.
        """
        linhas = self.Linha.browse()
        por_prof = {}
        for prof in (self.prof_med, self.prof_medrec, self.prof_medgest,
                     self.prof_dentrec):
            por_prof[prof] = self._linha(self._consulta(prof))
            linhas |= por_prof[prof]

        casos = (
            (self.medico, "gz_clinica.menu_minha_producao_med", self.prof_med),
            (self.medico_recepcao, "gz_clinica.menu_minha_producao_med",
             self.prof_medrec),
            (self.medico_gestor, "gz_clinica.menu_minha_producao_med",
             self.prof_medgest),
            (self.dentista_recepcao, "gz_clinica.menu_minha_producao_odo",
             self.prof_dentrec),
        )
        for usuario, menu, prof in casos:
            acao = self.env.ref(menu).action
            dominio = safe_eval(acao.domain or "[]", {"uid": usuario.id})
            vistas = self.Linha.with_user(usuario).search(
                [("id", "in", linhas.ids)] + dominio)
            self.assertEqual(vistas, por_prof[prof], usuario.login)
        # A mesma ação nos dois menus, com caminho próprio.
        med = self.env.ref("gz_clinica.menu_minha_producao_med").action
        self.assertEqual(
            self.env.ref("gz_clinica.menu_minha_producao_odo").action, med)
        self.assertEqual(med, self.env.ref("gz_clinica.action_minha_producao"))
        self.assertEqual(med.path, "clinica-minha-producao")
        self.assertNotEqual(
            med, self.env.ref("gz_clinica.action_rel_procedimentos"))
        # E o relatório da gestão continua com a filial inteira.
        self.assertEqual(
            self.Linha.with_user(self.medico_gestor).search(
                [("id", "in", linhas.ids)]), linhas)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fix_telas")
class TestFixListaEsperaFuso(TransactionCase):
    """A-09: o "hoje" da lista de espera é o da filial.

    O relógio fica parado às 01:30 UTC de 14/10/2026 — 22:30 de 13/10 em
    Brasília. A rotina roda como no servidor: sem fuso de usuário (UTC).
    """

    AGORA_UTC = "2026-10-14 01:30:00"
    HOJE_LOCAL = date(2026, 10, 13)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.gz_validar_agenda_profissional = False
        cls.Espera = cls.env["gz.clinica.lista.espera"]
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dr. Espera (fix A-09)", "is_profissional_saude": True,
            "company_id": cls.empresa.id})

    def _paciente(self, nome, **extra):
        return self.env["res.partner"].create(
            dict({"name": nome, "is_paciente": True}, **extra))

    def _espera(self, nome, data_limite=False, **extra):
        return self.Espera.with_context(tz="UTC").create(dict({
            "paciente_id": self._paciente(nome).id,
            "company_id": self.empresa.id,
            "data_limite": data_limite,
        }, **extra))

    @freeze_time(AGORA_UTC)
    def test_vermelho_a09_rotina_expira_pelo_dia_da_filial(self):
        ate_hoje = self._espera("Espera até hoje (fix)", self.HOJE_LOCAL)
        ate_ontem = self._espera("Espera até ontem (fix)",
                                 self.HOJE_LOCAL - timedelta(days=1))
        self.Espera.with_context(tz="UTC")._cron_expirar()
        self.assertEqual(ate_hoje.estado, "aguardando",
                         "às 22:30 de Brasília o prazo de hoje ainda vale")
        self.assertEqual(ate_ontem.estado, "expirado")

    @freeze_time(AGORA_UTC)
    def test_vermelho_a09_candidatos_da_vaga_pelo_dia_da_filial(self):
        ate_hoje = self._espera("Candidata até hoje (fix)", self.HOJE_LOCAL)
        vencida = self._espera("Candidata vencida (fix)",
                               self.HOJE_LOCAL - timedelta(days=1))
        fuso = pytz.timezone(FUSO)
        vaga = self.env["gz.clinica.consulta"].create({
            "paciente_id": self._paciente("Dono da vaga (fix)").id,
            "profissional_id": self.profissional.id,
            "company_id": self.empresa.id,
            "data_hora": fuso.localize(datetime.combine(
                self.HOJE_LOCAL + timedelta(days=5), time(10))).astimezone(
                    pytz.UTC).replace(tzinfo=None),
        })
        candidatos = self.Espera.with_context(tz="UTC") \
            .gz_candidatos_para_vaga(vaga, limite=50)
        self.assertIn(ate_hoje, candidatos)
        self.assertNotIn(vencida, candidatos)

    @freeze_time(AGORA_UTC)
    def test_vermelho_a09_preferencial_pelo_dia_da_filial(self):
        """60 × 365 dias completos AMANHÃ (local): hoje ainda não."""
        nascimento = self.HOJE_LOCAL + timedelta(days=1) \
            - timedelta(days=60 * 365)
        espera = self.Espera.with_context(tz="UTC").create({
            "paciente_id": self._paciente(
                "Quase preferencial (fix)", data_nascimento=nascimento).id,
            "company_id": self.empresa.id,
        })
        self.assertFalse(espera.preferencial)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fix_telas")
class TestFixContatoIntervaloZero(TransactionCase):
    """A-11: com intervalo zero o contatado continua na lista — e a ajuda
    passa a dizer isso (a regra não muda)."""

    def test_vermelho_a11_zero_nao_esconde_e_a_ajuda_diz_isso(self):
        ajuda = self.env["res.company"]._fields[
            "gz_contato_intervalo_dias"].help
        self.assertNotIn("dia seguinte", ajuda)
        self.assertIn("Zero = não esconde", ajuda)

        empresa = self.env.company
        empresa.partner_id.tz = FUSO
        empresa.write({"gz_validar_agenda_profissional": False,
                       "gz_contato_intervalo_dias": 0})
        profissional = self.env["hr.employee"].create({
            "name": "Dra. Contato (fix A-11)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": empresa.id})
        paciente = self.env["res.partner"].create(
            {"name": "Paciente Contato Zero (fix)", "is_paciente": True})
        hoje = empresa._gz_hoje()
        quando = pytz.timezone(FUSO).localize(datetime.combine(
            hoje - timedelta(days=20), time(8))).astimezone(
                pytz.UTC).replace(tzinfo=None)
        self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id,
            "profissional_id": profissional.id,
            "company_id": empresa.id,
            "data_hora": quando,
            "estado": "finalizada",
            "gz_retorno_previsto": hoje - timedelta(days=3),
        })
        Pendente = self.env["gz.clinica.contato.pendente"]

        def retorno():
            Pendente.invalidate_model()
            return Pendente.search([("paciente_id", "=", paciente.id),
                                    ("motivo", "=", "retorno")])

        retorno().action_gz_marcar_contatado()
        registro = self.env["gz.clinica.contato.registro"].search(
            [("paciente_id", "=", paciente.id)])
        self.assertEqual(len(registro), 1)
        # Um minuto depois do contato (o mesmo segundo é o único caso em
        # que a comparação estrita ainda o esconderia).
        registro.data = fields.Datetime.now() - timedelta(minutes=1)
        self.assertTrue(retorno(), "intervalo zero: continua na lista")
