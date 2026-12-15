# -*- coding: utf-8 -*-
"""Onda 1, tarefa A (P1 — C1/ENG-1/ODO-2/BUG-01/BUG-08 e S5): "um titular por UC" no MODELO e no
BANCO, com a regra D11 do dono (24/11/2026): RECUSA no MESMO convênio; em OUTRO convênio só o
ALERTA (`gz_uc_alerta`).

Vermelhos contra o main 959b622 (antes da tarefa): a ficha, a RPC e a solicitação do portal
criavam/religavam o segundo titular da mesma UC; a UC da linha mudava fora do aditivo; a remessa
casava a UC pelo texto exato ("0996.091-30" ≠ "996.091-30"); não havia chave, índice nem legado.
Guardas (passam antes e depois): a transferência de titularidade e o aditivo da mesma família.

Rodar: --test-tags gz_o1a
"""
import importlib.util
import pathlib

from dateutil.relativedelta import relativedelta
from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .comum import GzClinicaTestCase, docs_da_transferencia, marca_do_servidor

UC = "996.091-30"
UC_ZERO = "0996.091-30"
CHAVE = "99609130"
PASTA_MIGRACAO = pathlib.Path(__file__).parents[1] / "migrations" / "19.0.85.6.0"
INDICE = "gz_clinica_paciente_convenio_gz_um_titular_por_uc"
NEUTRA = "Esta UC já tem um titular ativo neste convênio"


def _cpf(nove):
    """CPF válido (com os dígitos verificadores) a partir de 9 dígitos, formatado."""
    numeros = [int(c) for c in nove]
    for peso in (10, 11):
        soma = sum(n * (peso - i) for i, n in enumerate(numeros))
        resto = (soma * 10) % 11
        numeros.append(0 if resto == 10 else resto)
    s = "".join(map(str, numeros))
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:])


def _migracao(nome):
    caminho = PASTA_MIGRACAO / nome
    spec = importlib.util.spec_from_file_location("gz_mig_o1a_" + nome.split("-")[0], caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class _UcTitular(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        Partner = cls.env["res.partner"]
        cls.coop = Partner.create({
            "name": "Cooperativa Um Titular (o1a)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.coop_b = Partner.create({
            "name": "Cooperativa Vizinha (o1a)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.carteirinha = Partner.create({
            "name": "Convênio de carteirinha (o1a)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0})
        for convenio in (cls.coop, cls.coop_b, cls.carteirinha):
            cls.env["gz.clinica.plano.comercial"].create({
                "name": "Plano o1a %s" % convenio.id, "convenio_id": convenio.id,
                "vigencia_inicio": "2020-01-01", "permanencia_meses": 0, "trocas_max": 20,
                "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="o1a_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(
            cls.env, login="o1a_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.n = 0

    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s o1a %02d" % (nome, self.n),
                                 vat=_cpf("4%02d55%04d" % (self.n, self.n)))

    def _titular(self, uc=UC, convenio=None, nome="Ana Titular", **extra):
        return self.Vinculo.create(dict({
            "paciente_id": self._pessoa(nome).id, "convenio_id": (convenio or self.coop).id,
            "numero_identificacao": uc, "data_adesao": self.hoje - relativedelta(months=3)},
            **extra))


# ═══════════════════════════════════════════════════════════════════════════════
# A chave, a trava (D11) e o índice
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o1a")
class TestO1aUmTitularPorUc(_UcTitular):

    def test_chave_sem_zeros_a_esquerda_so_na_cooperativa(self):
        uc = self.env["gz.clinica.uc"].create({"numero": "000.123-4", "cooperativa_id": self.coop.id})
        digitado = self._titular(UC_ZERO)
        da_lista = self._titular("qualquer coisa", uc_id=uc.id)
        carteirinha = self._titular(UC_ZERO, convenio=self.carteirinha)
        self.assertEqual(digitado.gz_uc_chave, CHAVE, "0996.091-30 = 996.091-30")
        self.assertEqual(da_lista.gz_uc_chave, "1234", "a UC da lista manda sobre o texto")
        self.assertFalse(carteirinha.gz_uc_chave, "no convênio de carteirinha não há UC")

    def test_ficha_mesmo_convenio_recusa_com_frase_neutra(self):
        primeiro = self._titular(UC, nome="Primeira Dona")
        for formato in (UC, UC_ZERO, "99609130"):
            with self.subTest(formato=formato), self.assertRaises(UserError) as erro:
                self._titular(formato, nome="Inquilino Novo")
            self.assertIn(NEUTRA, str(erro.exception))
            self.assertNotIn(primeiro.paciente_id.name, str(erro.exception),
                             "a frase nunca diz de quem é a UC")
        # um dependente da mesma família na mesma UC é o caso normal
        dependente = self.Vinculo.create({
            "paciente_id": self._pessoa("Filha").id, "convenio_id": self.coop.id,
            "tipo_titularidade": "dependente", "titular_id": primeiro.paciente_id.id,
            "numero_identificacao": UC_ZERO})
        self.assertTrue(dependente.ativo)

    def test_rpc_direto_da_recepcao_tambem_barrado(self):
        self._titular(UC)
        Vinc = self.Vinculo.with_user(self.recepcao)
        with self.assertRaisesRegex(UserError, NEUTRA):
            Vinc.create({"paciente_id": self._pessoa("Pela Rpc").id,
                         "convenio_id": self.coop.id, "numero_identificacao": UC_ZERO})
        # a marca forjada pelo cliente (True, e não a sentinela do servidor) não vale
        with self.assertRaisesRegex(UserError, NEUTRA):
            Vinc.with_context(gz_transferencia=True, gz_uc_legado=True).create({
                "paciente_id": self._pessoa("Forjado").id, "convenio_id": self.coop.id,
                "numero_identificacao": UC})
        with self.assertRaisesRegex(UserError, "só do sistema"):
            Vinc.with_context(gz_uc_legado=True).create({
                "paciente_id": self._pessoa("Legado Forjado").id, "convenio_id": self.coop.id,
                "numero_identificacao": "777.111-2", "gz_uc_legado": True})

    def test_ligar_ativo_e_virar_titular_sao_conferidos(self):
        self._titular(UC)
        parado = self._titular(UC, ativo=False, nome="Desligado")
        with self.assertRaisesRegex(UserError, "readesão"):
            parado.write({"ativo": True})
        self.assertFalse(parado.ativo)
        # outro titular desta cooperativa que tenta pegar a UC pelo número
        outro = self._titular("555.444-3", nome="Outro Titular")
        with self.assertRaisesRegex(UserError, "Editar contrato|" + NEUTRA):
            outro.write({"numero_identificacao": UC_ZERO})

    def test_outro_convenio_passa_com_alerta(self):
        """D11: os mesmos dígitos em outra cooperativa podem ser outra conta de luz."""
        aqui = self._titular(UC, nome="Da Cooperativa A")
        la = self._titular(UC_ZERO, convenio=self.coop_b, nome="Da Cooperativa B")
        self.assertTrue(la.ativo, "outro convênio não recusa")
        (aqui | la).invalidate_recordset(["gz_uc_alerta"])
        self.assertIn("outro convênio", aqui.gz_uc_alerta)
        self.assertIn("outro convênio", la.gz_uc_alerta)
        notas = " ".join(la.paciente_id.message_ids.mapped(lambda m: m.body or ""))
        self.assertIn("outro convênio", notas, "a ficha de quem entrou guarda o alerta")
        self.assertNotIn(aqui.paciente_id.name, notas, "sem dizer de quem")
        so = self._titular("123.987-6", nome="Sem Vizinho")
        self.assertFalse(so.gz_uc_alerta)
        self.assertTrue(self.Vinculo._gz_uc_alerta_de(self.coop, UC))
        self.assertFalse(self.Vinculo._gz_uc_ocupada(self.coop_b, "1239876"))

    def test_banco_recusa_mesmo_por_sql(self):
        """A garantia é do BANCO: nem o SQL direto põe dois titulares ativos na mesma UC."""
        self._titular(UC)
        parado = self._titular(UC, ativo=False, nome="Por SQL")
        self.env.flush_all()
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError), \
                self.env.cr.savepoint():
            self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET ativo = TRUE "
                                "WHERE id = %s", (parado.id,))

    def test_transferencia_de_titularidade_continua_passando(self):
        """Guarda: a transferência passa a família ao dependente sem dois titulares por um
        instante (a ordem nova; com o índice, a ordem antiga era recusada pelo banco)."""
        titular = self._titular(UC, nome="Pai Transfere")
        filho = self.Vinculo.create({
            "paciente_id": self._pessoa("Filho Assume").id, "convenio_id": self.coop.id,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
            "numero_identificacao": UC})
        irma = self.Vinculo.create({
            "paciente_id": self._pessoa("Irmã Fica").id, "convenio_id": self.coop.id,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
            "numero_identificacao": UC})
        titular.gz_transferir_titularidade(filho, motivo="Falecimento", **docs_da_transferencia())
        (titular | filho | irma).invalidate_recordset()
        self.assertEqual(filho.tipo_titularidade, "titular")
        self.assertTrue(filho.ativo)
        self.assertFalse(titular.ativo)
        self.assertEqual(irma.titular_id, filho.paciente_id)
        self.assertTrue(irma.ativo)

    def test_transferencia_com_o_antigo_ficando_como_dependente(self):
        titular = self._titular(UC, nome="Mãe Separa")
        conjuge = self.Vinculo.create({
            "paciente_id": self._pessoa("Cônjuge Assume").id, "convenio_id": self.coop.id,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
            "numero_identificacao": UC})
        titular.gz_transferir_titularidade(conjuge, "dependente", "Separação",
                                           **docs_da_transferencia("separacao"))
        (titular | conjuge).invalidate_recordset()
        self.assertEqual(conjuge.tipo_titularidade, "titular")
        self.assertEqual(titular.tipo_titularidade, "dependente")
        self.assertTrue(titular.ativo)


# ═══════════════════════════════════════════════════════════════════════════════
# S5: a UC da linha só muda pelo aditivo
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o1a")
class TestO1aUcSoPeloAditivo(_UcTitular):

    def test_uc_da_lista_nao_muda_fora_do_aditivo(self):
        titular = self._titular(UC)
        uc_nova = self.env["gz.clinica.uc"].create({"numero": "321.654-0",
                                                     "cooperativa_id": self.coop.id})
        for usuario in (self.env.user, self.recepcao):
            with self.subTest(usuario=usuario.login):
                Linha = titular.with_user(usuario)
                with self.assertRaisesRegex(UserError, "Editar contrato"):
                    Linha.write({"uc_id": uc_nova.id})
                with self.assertRaisesRegex(UserError, "Editar contrato"):
                    Linha.write({"numero_identificacao": "321.654-0"})
                with self.assertRaisesRegex(UserError, "Editar contrato"):
                    Linha.with_context(gz_transferencia=True).write(
                        {"numero_identificacao": "321.654-0"})
        titular.invalidate_recordset()
        self.assertEqual(titular.numero_identificacao, UC)
        # gravar o MESMO valor (o formulário devolvendo o que leu) passa
        titular.write({"numero_identificacao": UC})
        # o caminho do aditivo (a família inteira, com termo) muda
        titular.gz_aplicar_aditivo({"uc": {"de": UC, "para": "321.654-0"}, "rotulos": ["UC"]})
        titular.invalidate_recordset()
        self.assertEqual(titular.uc_id, uc_nova)
        self.assertEqual(titular.gz_uc_chave, "3216540")

    def test_carteirinha_de_convenio_comum_continua_editavel(self):
        vinculo = self._titular("CART-1", convenio=self.carteirinha)
        vinculo.write({"numero_identificacao": "CART-2"})
        self.assertEqual(vinculo.numero_identificacao, "CART-2")

    def test_aditivo_d11_mesmo_convenio_recusa_outro_passa(self):
        titular = self._titular(UC)
        self._titular("888.777-1", nome="Vizinho Mesmo Convênio")
        self._titular("444.333-2", convenio=self.coop_b, nome="Vizinho Outra Coop")
        self.assertTrue(titular.gz_uc_em_outra_familia("0888.777-1"), "pela chave")
        with self.assertRaisesRegex(UserError, "já tem um titular ativo"):
            titular.gz_aplicar_aditivo({"uc": {"de": UC, "para": "888.777-1"}, "rotulos": []})
        self.assertFalse(titular.gz_uc_em_outra_familia("444.333-2", qualquer_convenio=True),
                         "D11: em outro convênio não ocupa (só alerta)")
        titular.gz_aplicar_aditivo({"uc": {"de": UC, "para": "444.333-2"}, "rotulos": []})
        titular.invalidate_recordset()
        self.assertEqual(titular.gz_uc_chave, "4443332")
        self.assertTrue(titular.gz_uc_alerta)

    def test_view_da_aba_convenio_deixa_uc_so_leitura_na_linha_existente(self):
        arco = self.env.ref("gz_clinica.view_partner_form_paciente").arch_db
        self.assertRegex(arco, r'name="uc_id"[^>]*readonly="id"')


# ═══════════════════════════════════════════════════════════════════════════════
# A solicitação de convênio do portal
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o1a")
class TestO1aSolicitacaoPortal(_UcTitular):

    def _solicitacao(self, paciente, numero, convenio=None):
        return self.env["gz.clinica.solicitacao.cadastro"].sudo().create({
            "paciente_id": paciente.id, "solicitante_id": paciente.id, "tipo": "convenio",
            "convenio_id": (convenio or self.coop).id, "numero_identificacao": numero})

    def test_vinculo_existente_vira_aviso_e_nao_grava(self):
        titular = self._titular(UC)
        pedido = self._solicitacao(titular.paciente_id, "111.222-3")
        with self.assertRaisesRegex(UserError, "Editar contrato"):
            pedido.with_user(self.recepcao).action_aprovar()
        titular.invalidate_recordset()
        self.assertEqual(titular.numero_identificacao, UC, "a UC não muda pela solicitação")
        self.assertEqual(pedido.estado, "pendente")

    def test_titular_cancelado_nao_volta_pela_solicitacao(self):
        cancelado = self._titular(UC, ativo=False, nome="Cancelado Volta")
        pedido = self._solicitacao(cancelado.paciente_id, UC)
        with self.assertRaisesRegex(UserError, "Contrato novo"):
            pedido.with_user(self.recepcao).action_aprovar()
        cancelado.invalidate_recordset()
        self.assertFalse(cancelado.ativo, "nada de readesão calada")

    def test_solicitacao_nao_cria_vinculo_nem_com_uc_livre(self):
        """Q58 (correção 1 da obra 0512; antes: "vínculo novo com UC ocupada recusa"): aprovar a
        solicitação do portal não cria vínculo nenhum — a entrada é o fluxo do site (onde a UC é
        conferida), com UC ocupada ou livre."""
        self._titular(UC)
        novo = self._pessoa("Inquilino Portal")
        self._solicitacao(novo, UC_ZERO).with_user(self.recepcao).action_aprovar()
        self._solicitacao(novo, UC_ZERO, convenio=self.coop_b).with_user(
            self.recepcao).action_aprovar()
        self.assertFalse(self.Vinculo.search([("paciente_id", "=", novo.id)]))


# ═══════════════════════════════════════════════════════════════════════════════
# A remessa casa pela mesma chave (BUG-08)
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o1a")
class TestO1aRemessaPelaChave(_UcTitular):

    def _remessa(self, *linhas):
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.coop.id, "competencia": "2026-10"})
        for uc, cpf in linhas:
            self.env["gz.clinica.convenio.remessa.linha"].create({
                "remessa_id": remessa.id, "uc": uc, "cpf": cpf, "nome": "Nome da cooperativa",
                "competencia": "2026-10", "situacao": "ativo"})
        remessa.with_user(self.gestor).action_gz_conciliar()
        return remessa

    def test_uc_com_zero_a_esquerda_casa(self):
        titular = self._titular(UC)
        self.Vinculo.create({
            "paciente_id": self._pessoa("Dep Remessa").id, "convenio_id": self.coop.id,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
            "numero_identificacao": UC})
        remessa = self._remessa((UC_ZERO, ""))
        linha = remessa.linha_ids.filtered(lambda l: l.situacao == "ativo")
        self.assertEqual(linha.carteirinha_id, titular, "0996.091-30 casa com 996.091-30")
        self.assertNotEqual(linha.divergencia, "sem_cadastro")
        self.assertEqual(linha.dependentes_cadastrados, 1)
        self.assertFalse(remessa.linha_ids.filtered(lambda l: l.divergencia == "ausente_remessa"),
                         "o titular veio na remessa (com outro formato): não é ausente")

    def test_gemeas_pela_chave(self):
        self._titular(UC)
        remessa = self._remessa((UC_ZERO, ""), (UC, ""))
        self.assertEqual(set(remessa.linha_ids.mapped("divergencia")), {"duplicada"})


# ═══════════════════════════════════════════════════════════════════════════════
# A migração: legado, sem escolher ninguém
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o1a")
class TestO1aMigracao(_UcTitular):

    def _duplicar_como_antes(self):
        """A base de antes da regra: duas famílias ativas na mesma UC (o índice é tirado só neste
        teste — o DDL volta no rollback)."""
        a = self._titular(UC, nome="Antiga Um")
        b = self._titular("1.111-1", nome="Antiga Dois")
        c = self._titular("2.222-2", nome="Sozinha")
        self.env.flush_all()
        self.env.cr.execute("DROP INDEX %s" % INDICE)
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET numero_identificacao = %s, "
                            "gz_uc_chave = NULL WHERE id = %s", (UC_ZERO, b.id))
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET gz_uc_chave = NULL, "
                            "gz_uc_legado = NULL WHERE id IN %s", (tuple((a | c).ids),))
        self.env.invalidate_all()
        return a, b, c

    def _rodar(self):
        _migracao("pre-migrate.py").migrate(self.env.cr, "19.0.85.5.0")
        self.env.invalidate_all()

    def test_pre_migracao_marca_todas_as_linhas_e_o_indice_nasce(self):
        a, b, c = self._duplicar_como_antes()
        self._rodar()
        self.assertEqual((a.gz_uc_chave, b.gz_uc_chave, c.gz_uc_chave), (CHAVE, CHAVE, "22222"))
        self.assertTrue(a.gz_uc_legado and b.gz_uc_legado, "as duas, sem escolher ninguém")
        self.assertFalse(c.gz_uc_legado)
        for vinculo in a | b | c:
            self.assertEqual(vinculo.gz_uc_chave, self.Vinculo._gz_chave_de(
                vinculo.convenio_id, vinculo.uc_id, vinculo.numero_identificacao),
                "a chave do SQL é a do compute")
        # o índice do ORM nasce sobre a base migrada
        definicao = self.Vinculo._table_objects[INDICE]
        self.env.cr.execute("CREATE UNIQUE INDEX %s ON gz_clinica_paciente_convenio %s"
                            % (INDICE, definicao._index_definition))
        # um titular NOVO na UC legado é recusado
        with self.assertRaisesRegex(UserError, NEUTRA):
            self._titular(UC, nome="Terceiro")
        # a lista de trabalho e a atividade do administrador
        acao = self.env.ref("gz_clinica.action_gz_uc_legado")
        lista = self.Vinculo.search(eval(acao.domain))  # noqa: S307 - domínio fixo do XML
        self.assertEqual(lista & (a | b | c), a | b)
        _migracao("end-migrate.py").migrate(self.env.cr, "19.0.85.5.0")
        atividade = self.env["mail.activity"].search([
            ("res_model", "=", "res.partner"), ("res_id", "=", self.coop.id),
            ("summary", "ilike", "UC com mais de um titular")])
        # obra 2811 (F2.1/F2.2): uma tarefa do gestor para cada responsável da unidade do convênio
        # (a regra única), e não mais uma só ao administrador
        responsaveis = (self.coop.convenio_company_id
                        or self.env.company)._gz_contato_responsaveis()
        self.assertEqual(atividade.user_id, responsaveis)
        self.assertEqual(len(atividade), len(responsaveis))
        self.assertEqual(atividade.activity_type_id,
                         self.env.ref("gz_clinica.mail_activity_type_gestao_contratos"))
        for uma in atividade:
            self.assertIn(CHAVE, uma.note)
            self.assertNotIn(a.paciente_id.name, uma.note)
        _migracao("end-migrate.py").migrate(self.env.cr, "19.0.85.5.0")
        self.assertEqual(self.env["mail.activity"].search_count([
            ("res_model", "=", "res.partner"), ("res_id", "=", self.coop.id),
            ("summary", "ilike", "UC com mais de um titular")]), len(responsaveis), "não duplica")
        # resolvido pelo gestor (um sai), a marca sai sozinha
        b.with_context(gz_cancelamento_registrado=marca_do_servidor()).sudo().write(
            {"ativo": False})
        a.invalidate_recordset()
        self.assertFalse(a.gz_uc_legado)

    def test_migracao_sem_duplicata_nao_marca_nada(self):
        a = self._titular(UC)
        self._rodar()
        self.assertFalse(a.gz_uc_legado)
        self.assertEqual(a.gz_uc_chave, CHAVE)
        _migracao("pre-migrate.py").migrate(self.env.cr, None)    # instalação nova: nada

    def test_legado_e_so_do_sistema(self):
        a = self._titular(UC)
        with self.assertRaisesRegex(UserError, "só do sistema"):
            a.write({"gz_uc_legado": True})
        with self.assertRaisesRegex(UserError, "só do sistema"):
            a.with_user(self.recepcao).with_context(gz_uc_legado=True).write({"gz_uc_legado": True})
