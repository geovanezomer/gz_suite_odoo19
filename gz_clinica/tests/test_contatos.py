# -*- coding: utf-8 -*-
"""Contatos a fazer — uma lista só, com o motivo (tarefa R2; D5, Q3).

A recepção tinha várias listas soltas (retornos pendentes na consulta,
orçamentos no plano, aniversariantes em lugar nenhum) e nenhuma memória de
quem já foi procurado. Agora há UMA lista, `gz.clinica.contato.pendente`
(visão SQL), com nove motivos, e o registro `gz.clinica.contato.registro`
("não repetir antes de N dias").

Vermelhos declarados (decisao_admin §4.3, R2) — os de número 3 a 5 (envio
pelo WhatsApp e `{link_agenda}`) estão em
`gz_clinica_whatsapp/tests/test_contato_whatsapp.py`:
  1. cada motivo aparece para a sua fixture;
  2. contato registrado há menos de N dias some daquele motivo.

Datas sempre relativas a "hoje" NO FUSO DA EMPRESA (America/Sao_Paulo,
fixado no setUpClass), das 08h locais em diante.

Rodar: --test-tags gz_up_r2
"""
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.gz_clinica.models.gz_selecoes import MOTIVOS_CONTATO

from .comum import GzClinicaTestCase

JANELAS_PADRAO = {
    "gz_paciente_risco_meses": 6, "gz_paciente_inativo_meses": 12,
    "gz_paciente_risco_meses_odonto": 3,
    "gz_paciente_inativo_meses_odonto": 6,
}
INDICE = {codigo: i for i, (codigo, _rotulo) in enumerate(MOTIVOS_CONTATO)}
RELACIONAMENTO = {"em_risco", "inativo", "aniversario"}


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r2")
class TestContatos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Employee = cls.env["hr.employee"]
        Tipo = cls.env["gz.clinica.tipo.consulta"]
        cls.empresa = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Unidade B (R2)"})
        for empresa in cls.empresa | cls.empresa_b:
            empresa.partner_id.tz = "America/Sao_Paulo"
            empresa.gz_validar_agenda_profissional = False
            empresa.write(dict(JANELAS_PADRAO, gz_contato_intervalo_dias=30))
        cls.tipo_med = Tipo.create(
            {"name": "Consulta médica (R2)", "tipo": "medica"})
        cls.tipo_odo = Tipo.create(
            {"name": "Consulta odontológica (R2)", "tipo": "odontologica"})
        cls.profissionais = {}
        for empresa in cls.empresa | cls.empresa_b:
            for odonto, tipo in ((False, "medico"), (True, "dentista")):
                cls.profissionais[empresa.id, odonto] = Employee.create({
                    "name": "%s %s (R2)" % (tipo, empresa.name),
                    "tipo_profissional": tipo,
                    "is_profissional_saude": True,
                    "company_id": empresa.id,
                })
        cls.Pendente = cls.env["gz.clinica.contato.pendente"]
        cls.Registro = cls.env["gz.clinica.contato.registro"]
        cls._seq = 0

    # ── auxiliares ────────────────────────────────────────────────────
    def _hoje(self, empresa=None):
        fuso = (empresa or self.empresa)._gz_fuso()
        return pytz.UTC.localize(fields.Datetime.now()).astimezone(
            fuso).date()

    def _quando(self, dias=0, meses=0, hora=8, empresa=None):
        """UTC ingênuo de "hoje + dias − meses", na hora local pedida."""
        empresa = empresa or self.empresa
        fuso = empresa._gz_fuso()
        dia = self._hoje(empresa) + relativedelta(months=-meses, days=dias)
        return fuso.localize(datetime.combine(dia, time(hora))).astimezone(
            pytz.UTC).replace(tzinfo=None)

    def _consulta(self, paciente, quando, estado="agendada", empresa=None,
                  odonto=False, **vals):
        """Consulta direto no estado pedido. Cada uma 45 min depois da
        anterior, no mesmo dia local: o mesmo profissional nunca colide."""
        empresa = empresa or self.empresa
        type(self)._seq += 1
        return self.env["gz.clinica.consulta"].create(dict({
            "paciente_id": paciente.id,
            "profissional_id": self.profissionais[empresa.id, odonto].id,
            "tipo_consulta_id": (self.tipo_odo if odonto
                                 else self.tipo_med).id,
            "data_hora": quando + timedelta(minutes=45 * (self._seq % 11)),
            "estado": estado,
            "company_id": empresa.id,
        }, **vals))

    def _plano(self, paciente, estado, validade=None, executado=False,
               empresa=None):
        empresa = empresa or self.empresa
        return self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": paciente.id,
            "company_id": empresa.id,
            "profissional_id": self.profissionais[empresa.id, True].id,
            "estado": estado,
            "validade": validade,
            "linha_ids": [Command.create({
                "descricao": "Item do plano (R2)", "quantidade": 1,
                "valor_unitario": 150.0, "executado": executado})],
        })

    def _paciente(self, nome, **extra):
        return self._gz_paciente(nome + " (R2)", **extra)

    def _nascido_para(self, dias):
        """Data de nascimento (30 anos atrás) com aniversário em "hoje + dias"."""
        return self._hoje() + timedelta(days=dias) - relativedelta(years=30)

    def _linhas(self, *pacientes, modelo=None):
        # `modelo` é um recordset VAZIO (falso): `or` cairia no superusuário.
        Pendente = self.Pendente if modelo is None else modelo
        Pendente.invalidate_model()
        return Pendente.search(
            [("paciente_id", "in", [p.id for p in pacientes])])

    def _motivos(self, paciente, modelo=None):
        return set(self._linhas(paciente, modelo=modelo).mapped("motivo"))

    def _linha(self, paciente, motivo):
        linha = self._linhas(paciente).filtered(lambda l: l.motivo == motivo)
        self.assertEqual(len(linha), 1, "%s em %s" % (paciente.name, motivo))
        return linha

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 1 — cada motivo aparece para a sua fixture
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_1_cada_motivo_aparece_para_a_sua_fixture(self):
        hoje = self._hoje()
        # Confirmação de amanhã: sem resposta ou aguardando; quem já
        # confirmou não entra.
        p_conf = self._paciente("Confirmar amanhã")
        c_conf = self._consulta(p_conf, self._quando(dias=1))
        p_aguarda = self._paciente("Aguardando resposta")
        self._consulta(p_aguarda, self._quando(dias=1),
                       gz_confirmada="aguardando")
        p_conf_ok = self._paciente("Já confirmou")
        self._consulta(p_conf_ok, self._quando(dias=1),
                       gz_confirmada="confirmada")
        # Avisou que não vem e a consulta continua agendada.
        p_desm = self._paciente("Avisou que não vem")
        c_desm = self._consulta(p_desm, self._quando(dias=3),
                                gz_confirmada="desmarcou")
        # Retorno vencido × retorno ainda no prazo.
        p_ret = self._paciente("Retorno vencido")
        c_ret = self._consulta(p_ret, self._quando(dias=-20),
                               estado="finalizada",
                               gz_retorno_previsto=hoje - timedelta(days=5))
        p_ret_prazo = self._paciente("Retorno no prazo")
        self._consulta(p_ret_prazo, self._quando(dias=-20),
                       estado="finalizada",
                       gz_retorno_previsto=hoje + timedelta(days=10))
        # Falta sem remarcação × falta remarcada.
        p_falta = self._paciente("Faltou")
        c_falta = self._consulta(p_falta, self._quando(dias=-5),
                                 estado="falta")
        p_falta_rem = self._paciente("Faltou e remarcou")
        falta_rem = self._consulta(p_falta_rem, self._quando(dias=-6),
                                   estado="falta")
        self._consulta(p_falta_rem, self._quando(dias=4),
                       gz_remarcada_de_id=falta_rem.id)
        # Orçamento na validade × vencido.
        p_orc = self._paciente("Orçamento aberto")
        plano_orc = self._plano(p_orc, "apresentado",
                                validade=hoje + timedelta(days=10))
        p_orc_venc = self._paciente("Orçamento vencido")
        self._plano(p_orc_venc, "apresentado",
                    validade=hoje - timedelta(days=1))
        # Tratamento aprovado sem consulta × com consulta marcada.
        p_trat = self._paciente("Tratamento parado")
        plano_trat = self._plano(p_trat, "aprovado")
        p_trat_ag = self._paciente("Tratamento agendado")
        self._plano(p_trat_ag, "aprovado")
        self._consulta(p_trat_ag, self._quando(dias=5), odonto=True)
        # Em risco (na filial B), inativo e ativo.
        p_risco = self._paciente("Em risco")
        self._consulta(p_risco, self._quando(meses=7, empresa=self.empresa_b),
                       estado="finalizada", empresa=self.empresa_b)
        p_inat = self._paciente("Inativo")
        self._consulta(p_inat, self._quando(meses=13), estado="finalizada")
        p_ativo = self._paciente("Ativo")
        self._consulta(p_ativo, self._quando(meses=2), estado="finalizada")
        # Aniversário em dois dias × em dez.
        p_aniv = self._paciente("Aniversariante",
                                data_nascimento=self._nascido_para(2))
        p_aniv_longe = self._paciente("Aniversário longe",
                                      data_nascimento=self._nascido_para(10))

        esperado = {
            p_conf: {"confirmacao"}, p_aguarda: {"confirmacao"},
            p_conf_ok: set(), p_desm: {"desmarcou"}, p_ret: {"retorno"},
            p_ret_prazo: set(), p_falta: {"falta"}, p_falta_rem: set(),
            p_orc: {"orcamento"}, p_orc_venc: set(),
            p_trat: {"tratamento"}, p_trat_ag: set(),
            p_risco: {"em_risco"}, p_inat: {"inativo"}, p_ativo: set(),
            p_aniv: {"aniversario"}, p_aniv_longe: set(),
        }
        linhas = self._linhas(*esperado)
        self.assertEqual(
            {p.name: set(linhas.filtered(
                lambda l, p=p: l.paciente_id == p).mapped("motivo"))
             for p in esperado},
            {p.name: motivos for p, motivos in esperado.items()})

        # id estável (origem × 16 + índice do motivo), origem e tipo.
        for paciente, motivo, origem in (
                (p_conf, "confirmacao", c_conf), (p_desm, "desmarcou", c_desm),
                (p_ret, "retorno", c_ret), (p_falta, "falta", c_falta),
                (p_orc, "orcamento", plano_orc),
                (p_trat, "tratamento", plano_trat),
                (p_risco, "em_risco", p_risco), (p_inat, "inativo", p_inat),
                (p_aniv, "aniversario", p_aniv)):
            linha = linhas.filtered(
                lambda l, p=paciente, m=motivo: l.paciente_id == p
                and l.motivo == m)
            self.assertEqual(linha.id, origem.id * 16 + INDICE[motivo], motivo)
            self.assertEqual((linha.origem_model, linha.origem_id),
                             (origem._name, origem.id), motivo)
            self.assertEqual(
                linha.tipo_contato,
                "relacionamento" if motivo in RELACIONAMENTO
                else "operacional", motivo)

        def linha(paciente):
            return linhas.filtered(lambda l: l.paciente_id == paciente)

        self.assertEqual(linha(p_conf).data_referencia,
                         hoje + timedelta(days=1))
        self.assertEqual(linha(p_conf).company_id, self.empresa)
        self.assertEqual(linha(p_conf).referencia, c_conf.name)
        self.assertEqual(linha(p_ret).data_referencia,
                         hoje - timedelta(days=5))
        self.assertEqual(linha(p_orc).data_referencia,
                         hoje + timedelta(days=10))
        self.assertEqual(linha(p_orc).valor, 150.0)
        self.assertEqual(linha(p_trat).valor, 150.0)
        self.assertEqual(linha(p_risco).company_id, self.empresa_b)
        self.assertEqual(linha(p_risco).profissional_id,
                         self.profissionais[self.empresa_b.id, False])
        self.assertFalse(linha(p_aniv).company_id,
                         "aniversário é do paciente, não de uma filial")
        self.assertEqual(linha(p_aniv).data_referencia,
                         hoje + timedelta(days=2))
        self.assertEqual(len(set(linhas.ids)), len(linhas), "id repetido")

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 2 — "não repetir antes de N dias"
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_2_contato_registrado_some_do_motivo_por_n_dias(self):
        hoje = self._hoje()
        paciente = self._paciente("Contatado",
                                  data_nascimento=self._nascido_para(1))
        self._consulta(paciente, self._quando(dias=-20), estado="finalizada",
                       gz_retorno_previsto=hoje - timedelta(days=3))
        self.assertEqual(self._motivos(paciente), {"retorno", "aniversario"})

        self._linha(paciente, "retorno").action_gz_marcar_contatado()
        registro = self.Registro.search([("paciente_id", "=", paciente.id)])
        self.assertEqual(len(registro), 1)
        self.assertEqual(
            (registro.motivo, registro.canal, registro.company_id,
             registro.user_id),
            ("retorno", "telefone", self.empresa, self.env.user))
        # Só o motivo contatado sai; o aniversário continua.
        self.assertEqual(self._motivos(paciente), {"aniversario"})

        # Contato mais antigo que o intervalo: volta, com a data dele.
        registro.data = fields.Datetime.now() - timedelta(days=31)
        retorno = self._linha(paciente, "retorno")
        self.assertEqual(retorno.ultimo_contato_em, registro.data)

        # Intervalo maior na filial: some de novo.
        self.empresa.gz_contato_intervalo_dias = 45
        self.assertEqual(self._motivos(paciente), {"aniversario"})

    # ══════════════════════════════════════════════════════════════════
    # Classificação em risco / inativo
    # ══════════════════════════════════════════════════════════════════
    def test_em_risco_pelas_janelas_da_filial_da_ultima_consulta(self):
        paciente = self._paciente("Janela da filial B")
        self._consulta(paciente, self._quando(meses=4, empresa=self.empresa_b),
                       estado="finalizada", empresa=self.empresa_b)
        self.assertEqual(self._motivos(paciente), set(), "4 meses = ativo")

        # A filial B encurta a janela médica: a mesma consulta vira risco
        # pela regra de B — a mesma conta de `gz_situacao_paciente`.
        self.empresa_b.gz_paciente_risco_meses = 3
        self.assertEqual(self._motivos(paciente), {"em_risco"})
        paciente.invalidate_recordset()
        self.assertEqual(
            paciente.with_company(self.empresa_b).gz_situacao_paciente,
            "em_risco")
        self.assertEqual(
            paciente.with_company(self.empresa).gz_situacao_paciente,
            "ativo", "as janelas da A não mudaram")

        # Consulta mais nova em QUALQUER filial manda.
        self._consulta(paciente, self._quando(meses=1), estado="finalizada")
        self.assertEqual(self._motivos(paciente), set())

    def test_melhor_das_duas_areas(self):
        so_odonto = self._paciente("Só odonto há 4 meses")
        self._consulta(so_odonto, self._quando(meses=4), estado="finalizada",
                       odonto=True)
        as_duas = self._paciente("Odonto 4 e médico 5 meses")
        self._consulta(as_duas, self._quando(meses=4), estado="finalizada",
                       odonto=True)
        self._consulta(as_duas, self._quando(meses=5), estado="finalizada")
        self.assertEqual(self._motivos(so_odonto), {"em_risco"})
        self.assertEqual(self._motivos(as_duas), set(),
                         "o médico há 5 meses ainda está na janela")

    def test_janelas_mantem_a_lista_curta(self):
        """Cada ramo tem limite de data (é também o que mantém o SQL no
        índice): inativo há mais de 24 meses, falta de mais de 30 dias e
        quem já tem consulta marcada saem."""
        frio = self._paciente("Inativo há 40 meses")
        self._consulta(frio, self._quando(meses=40), estado="finalizada")
        inativo = self._paciente("Inativo há 30 meses")
        self._consulta(inativo, self._quando(meses=30), estado="finalizada")
        falta_velha = self._paciente("Falta de 40 dias")
        self._consulta(falta_velha, self._quando(dias=-40), estado="falta")
        risco_marcado = self._paciente("Em risco com consulta marcada")
        self._consulta(risco_marcado, self._quando(meses=7),
                       estado="finalizada")
        self._consulta(risco_marcado, self._quando(dias=10))
        falta_e_veio = self._paciente("Faltou e veio depois")
        self._consulta(falta_e_veio, self._quando(dias=-10), estado="falta")
        self._consulta(falta_e_veio, self._quando(dias=-3),
                       estado="finalizada")

        self.assertEqual(self._motivos(frio), set())
        self.assertEqual(self._motivos(inativo), {"inativo"})
        self.assertEqual(self._motivos(falta_velha), set())
        self.assertEqual(self._motivos(risco_marcado), set())
        self.assertEqual(self._motivos(falta_e_veio), set())

    def test_indices_que_servem_a_lista_existem(self):
        self.env.cr.execute(
            "SELECT indexname FROM pg_indexes WHERE indexname IN %s",
            [("gz_clinica_consulta_gz_contato_retorno_idx",
              "gz_clinica_consulta_gz_contato_aberta_idx",
              "gz_clinica_plano_tratamento_gz_contato_plano_idx",
              "res_partner_gz_contato_aniversario_idx",
              "res_partner_gz_contato_ultima_consulta_idx",
              "gz_clinica_contato_registro_gz_paciente_motivo_data_idx")])
        self.assertEqual(len(self.env.cr.fetchall()), 6)

    # ══════════════════════════════════════════════════════════════════
    # Acesso (2 filiais)
    # ══════════════════════════════════════════════════════════════════
    def _usuario(self, login, grupos, empresas):
        return self.env["res.users"].create({
            "name": login, "login": login,
            "email": "%s@exemplo.test" % login,
            "company_id": empresas[0].id,
            "company_ids": [Command.set([e.id for e in empresas])],
            "group_ids": [Command.set(
                [self.env.ref(g).id for g in ("base.group_user",) + grupos])],
        })

    def test_regra_de_empresa_e_aniversario_sem_filial(self):
        p_a = self._paciente("Falta na A")
        self._consulta(p_a, self._quando(dias=-2), estado="falta")
        p_b = self._paciente("Falta na B")
        self._consulta(p_b, self._quando(dias=-2, empresa=self.empresa_b),
                       estado="falta", empresa=self.empresa_b)
        p_aniv = self._paciente("Aniversário",
                                data_nascimento=self._nascido_para(0))
        recepcao = self._usuario("gz_r2_recepcao",
                                 ("gz_clinica.group_recepcao",),
                                 [self.empresa, self.empresa_b])

        so_a = self.Pendente.with_user(recepcao).with_context(
            allowed_company_ids=[self.empresa.id])
        self.assertEqual(
            set(self._linhas(p_a, p_b, p_aniv, modelo=so_a)
                .mapped("paciente_id").ids),
            {p_a.id, p_aniv.id})
        as_duas = self.Pendente.with_user(recepcao).with_context(
            allowed_company_ids=[self.empresa.id, self.empresa_b.id])
        self.assertEqual(
            set(self._linhas(p_a, p_b, p_aniv, modelo=as_duas)
                .mapped("paciente_id").ids),
            {p_a.id, p_b.id, p_aniv.id})

        medico = self._usuario("gz_r2_medico", ("gz_clinica.group_medico",),
                               [self.empresa])
        with self.assertRaises(AccessError):
            self.Pendente.with_user(medico).search([])

    def test_recepcao_marca_contatado(self):
        hoje = self._hoje()
        paciente = self._paciente("Contato pela recepção",
                                  data_nascimento=self._nascido_para(0))
        # Dois retornos vencidos: duas linhas do mesmo paciente × motivo.
        for dias in (-30, -20):
            self._consulta(paciente, self._quando(dias=dias),
                           estado="finalizada",
                           gz_retorno_previsto=hoje - timedelta(days=2))
        recepcao = self._usuario("gz_r2_recepcao2",
                                 ("gz_clinica.group_recepcao",),
                                 [self.empresa])
        Pendente = self.Pendente.with_user(recepcao)
        linhas = self._linhas(paciente, modelo=Pendente)
        self.assertEqual(sorted(linhas.mapped("motivo")),
                         ["aniversario", "retorno", "retorno"])
        # Em lote, pelo balcão: um registro por paciente × motivo.
        linhas.with_context(
            gz_contato_canal="balcao").action_gz_marcar_contatado()
        registros = self.Registro.search([("paciente_id", "=", paciente.id)])
        self.assertEqual(
            sorted(registros.mapped(lambda r: (r.motivo, r.canal,
                                               r.company_id.id,
                                               r.user_id.id))),
            [("aniversario", "balcao", self.empresa.id, recepcao.id),
             ("retorno", "balcao", self.empresa.id, recepcao.id)])
        self.assertFalse(self._linhas(paciente, modelo=Pendente))
        with self.assertRaisesRegex(UserError, "Canal de contato desconhecido"):
            linhas.with_context(gz_contato_canal="email") \
                ._gz_registrar_contato("email")

    # ══════════════════════════════════════════════════════════════════
    # Tela: lista, origem, menu e configuração
    # ══════════════════════════════════════════════════════════════════
    def test_linha_abre_a_origem(self):
        paciente = self._paciente("Abre origem",
                                  data_nascimento=self._nascido_para(0))
        falta = self._consulta(paciente, self._quando(dias=-2), estado="falta")
        acao = self._linha(paciente, "falta").action_gz_abrir_origem()
        self.assertEqual((acao["res_model"], acao["res_id"]),
                         ("gz.clinica.consulta", falta.id))
        acao = self._linha(paciente, "aniversario").action_gz_abrir_origem()
        self.assertEqual((acao["res_model"], acao["res_id"]),
                         ("res.partner", paciente.id))

    def test_lista_menu_e_painel_lateral(self):
        acao = self.env.ref("gz_clinica.action_contatos_fazer")
        self.assertEqual(acao.res_model, "gz.clinica.contato.pendente")
        menu = self.env.ref("gz_clinica.menu_contatos_fazer")
        # PRD-4 (11/11/2026): a confirmação de amanhã é rotina do dia — mora na Recepção
        self.assertEqual(menu.parent_id, self.env.ref("gz_clinica.menu_recepcao"))
        self.assertEqual(menu.sequence, 15)
        self.assertEqual(menu.action, acao)
        self.assertEqual(
            set(menu.group_ids), {self.env.ref(x) for x in (
                "gz_clinica.group_recepcao", "gz_clinica.group_gestor",
                "base.group_system")})

        vistas = self.Pendente.get_views(
            [(False, "list"), (acao.search_view_id.id, "search")])["views"]
        lista = etree.fromstring(vistas["list"]["arch"])
        self.assertEqual(
            (lista.get("action"), lista.get("type"), lista.get("create")),
            ("action_gz_abrir_origem", "object", "0"))
        # O da linha (filho direto do <list>); o do <header> é o em lote.
        contatado = lista.xpath("/list/button[@name='action_gz_marcar_contatado']")
        self.assertEqual(len(contatado), 1)
        self.assertEqual(contatado[0].get("icon"), "fa-check")
        self.assertFalse(contatado[0].get("string"), "botão só com ícone")
        self.assertTrue(contatado[0].get("title"))
        busca = etree.fromstring(vistas["search"]["arch"])
        self.assertEqual(
            set(busca.xpath("//searchpanel/field/@name")),
            {"motivo", "company_id"})

    def test_intervalo_nao_pode_ser_negativo(self):
        with self.assertRaisesRegex(ValidationError, "não pode ser negativo"):
            self.empresa.gz_contato_intervalo_dias = -1
