# -*- coding: utf-8 -*-
"""FR14 (26/10/2026): "Exclusão ou cancelamento" — a recepção gera o termo pelo CPF do titular,
imprime, anexa o papel assinado e o sistema conclui a saída SOZINHO (sem o gestor), sem multa dupla.

Vermelho contra `r13b`: a rota, o botão, os campos `gz_rc_saida_*` e a chave global não existem.

Rodar: --test-tags gz_up_fr14
"""
import base64
import re
from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from ..models.contrato_dependentes import TEXTO_OUTRA_UNIDADE
from .comum import AREA, ATO, CSRF, jpeg, codigo_da_folha
from .comum_r3 import CPF_DIGITOS
from .comum_r4 import _R4

SAIDA = AREA + "/saida"
#: um CPF válido sem cadastro nenhum (o sistema antigo)
CPF_ANTIGO = _cpf("731846205")
#: a chave global (literal: o teste carrega também contra o código antigo, para o vermelho)
PARAMETRO_ELETRONICA = "gz_portal_recepcao.saida_eletronica"


@tagged("post_install", "-at_install", "gz_up_fr14", "gz_portal_recepcao")
class TestFr14Saida(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        # o padrão do dono: a assinatura eletrônica destes termos nasce DESLIGADA
        self.env["ir.config_parameter"].sudo().set_param(PARAMETRO_ELETRONICA, "False")

    # ── apoio ──────────────────────────────────────────────────────────
    def _buscar(self, tipo, cpf):
        html = self.url_open(SAIDA).text
        csrf = CSRF.search(html).group(1)
        with mute_logger(*SILENCIO):
            return self.url_open(SAIDA, data={"csrf_token": csrf, "etapa": "buscar", "tipo": tipo,
                                              "cpf": cpf})

    def _salvar(self, tipo, cpf, motivo, **extra):
        pagina = self._buscar(tipo, cpf)
        self.assertEqual(pagina.status_code, 200, pagina.text[-800:])
        dados = {"csrf_token": CSRF.search(pagina.text).group(1),
                 "ato": ATO.search(pagina.text).group(1), "etapa": "salvar", "tipo": tipo,
                 "cpf": cpf, "motivo": motivo}
        dados.update(extra)
        with mute_logger(*SILENCIO):
            return pagina, self.url_open(SAIDA, data=dados, allow_redirects=False)

    def _termo(self, resposta):
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        return self.env["gz.contrato"].sudo().browse(numero)

    def _anexar(self, termo):
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        dados = {"csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                 "codigo_folha": codigo_da_folha(termo)}
        arquivo = {"arquivo": ("termo.jpg", base64.b64decode(jpeg((20, 90, 20))), "image/jpeg")}
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA + "/%d/anexar" % termo.id, data=dados, files=arquivo,
                                     allow_redirects=False)
        termo.invalidate_recordset()
        return resposta

    def _fora_dos_7_dias(self):
        self.patch(type(self.env["gz.recepcao.desistencia"]), "_gz_prazo",
                   lambda self, unidade, assinatura_em, adesao_em: date(2000, 1, 1))

    def _multas(self, vinculo):
        return vinculo.evento_ids.filtered(lambda e: e.tipo == "multa")

    def _gestor_abre_termos(self):
        """V4 (OPS-1): a conferência da multa é no termo (backend): o gestor precisa abrir termos
        ("Contratos: usuário")."""
        self.gestor.sudo().write({"group_ids": [(4, self.env.ref(
            "gz_contratos.group_gz_contrato_user").id)]})

    # ── o botão ────────────────────────────────────────────────────────
    def test_botao_na_lista(self):
        html = self.url_open(AREA).text
        # OP (25/11): o menu "Alterar dependentes ou editar contrato" (o /saida sem pessoa vem para cá)
        self.assertIn('href="/recepcao/contratos/alterar"', html)
        self.assertIn("Alterar dependentes ou editar contrato", html)

    # ── cancelamento: a recepção conclui, a multa UMA vez ──────────────
    def test_cancelamento_em_papel_conclui_e_cobra_a_multa_uma_vez(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        familia = self._familia(vinculo)
        self.assertTrue(familia)
        self._fora_dos_7_dias()
        hoje = self.unidade._gz_hoje()
        esperado, _meses = vinculo.gz_calcular_multa(hoje)
        self.assertTrue(esperado, "o cenário precisa de multa")
        pagina, resposta = self._salvar("cancelamento", CPF_DIGITOS, "custo")
        self.assertIn("Multa por saída antecipada", pagina.text)
        termo = self._termo(resposta)
        self.assertEqual(termo.gz_rc_saida, "cancelamento")
        self.assertFalse(termo.envio_pendente, "nada vai ao celular: é papel")
        self.assertFalse(termo.request_id)
        self.assertEqual(termo.gz_rc_saida_multa, esperado)
        self.assertIn(("%.2f" % esperado).replace(".", ","), str(termo.corpo_renderizado or ""))
        pdf = self.url_open(SAIDA + "/%d/pdf" % termo.id)
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.headers.get("Content-Type"), "application/pdf")
        self.assertTrue(vinculo.ativo, "imprimir não cancela")
        resposta = self._anexar(termo)
        self.assertIn("aviso=saida_concluida", resposta.headers.get("Location", ""),
                      resposta.text[-1500:])
        self.assertEqual(termo.estado, "assinado")
        self.assertEqual(termo.assinatura_meio, "papel")
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo)
        self.assertFalse(any(familia.mapped("ativo")), "a família sai junto")
        # V4 (conselho V3, OPS-1; dono 09/11 19:04): com multa a cobrar, o convênio cancela na hora
        # e a multa espera a conferência do gestor ANTES de ser faturada
        self.assertFalse(self._multas(vinculo), "a multa não é faturada antes do gestor")
        self.assertEqual(termo.gz_rc_saida_multa_estado, "a_conferir")
        self.assertIn("conferência do gestor", termo.gz_rc_saida_resultado)
        tarefa = termo.activity_ids.filtered(lambda a: a.user_id == self.gestor)
        self.assertEqual(len(tarefa), 1, "a tarefa ao gestor")
        with self.assertRaises(AccessError):
            termo.with_user(self.recep).action_gz_rc_multa_faturar()
        self._gestor_abre_termos()
        termo.with_user(self.gestor).action_gz_rc_multa_faturar()
        termo.invalidate_recordset()
        vinculo.invalidate_recordset()
        self.assertEqual(termo.gz_rc_saida_multa_estado, "faturada")
        self.assertEqual(termo.gz_rc_saida_multa_por_id, self.gestor)
        self.assertEqual(len(self._multas(vinculo)), 1)
        self.assertEqual(self._multas(vinculo).valor, esperado)
        self.assertFalse(termo.activity_ids, "a tarefa do gestor fecha")
        with self.assertRaises(UserError):
            termo.with_user(self.gestor).action_gz_rc_multa_faturar()
        self.assertEqual(len(self._multas(vinculo)), 1, "sem multa dupla")
        outros = self.env["gz.contrato"].sudo().search(
            [("vinculo_id", "=", vinculo.id), ("efeito", "=", "cancelamento"),
             ("id", "!=", termo.id)])
        self.assertFalse(outros, "sem um segundo termo de cancelamento")
        # o lembrete da cooperativa, na lista e no termo, até o "Sim" do "Já enviou?" (V4)
        lista = self.url_open(AREA).text
        self.assertIn("avise a cooperativa — cancelamento da UC", lista)
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        with mute_logger(*SILENCIO):
            self.url_open(SAIDA + "/%d/cooperativa" % termo.id, data={
                "csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1)},
                allow_redirects=False)
        termo.invalidate_recordset()
        self.assertTrue(termo.gz_rc_saida_coop_em)
        self.assertNotIn("cancelamento da UC", self.url_open(AREA).text)

    def test_cancelamento_com_multa_o_gestor_pode_nao_cobrar(self):
        """V4 (OPS-1): na conferência, o gestor pode decidir não cobrar a multa (o convênio
        continua cancelado; nada é faturado)."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._fora_dos_7_dias()
        _p, resposta = self._salvar("cancelamento", CPF_DIGITOS, "custo")
        termo = self._termo(resposta)
        self._anexar(termo)
        self.assertEqual(termo.gz_rc_saida_multa_estado, "a_conferir")
        self._gestor_abre_termos()
        termo.with_user(self.gestor).action_gz_rc_multa_dispensar()
        termo.invalidate_recordset()
        vinculo.invalidate_recordset()
        self.assertEqual(termo.gz_rc_saida_multa_estado, "dispensada")
        self.assertFalse(vinculo.ativo)
        self.assertFalse(self._multas(vinculo))
        self.assertIn("não cobrada", termo.gz_rc_saida_resultado)

    def test_cancelamento_nos_7_dias_sem_multa(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        pagina, resposta = self._salvar("cancelamento", CPF_DIGITOS, "nao_usa")
        self.assertIn("sem multa", pagina.text)
        termo = self._termo(resposta)
        self.assertTrue(termo.gz_rc_saida_isenta)
        self._anexar(termo)
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo)
        self.assertFalse(self._multas(vinculo))

    def test_termo_de_cancelamento_ja_encerrado_nao_cobra_de_novo(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._fora_dos_7_dias()
        _pagina, resposta = self._salvar("cancelamento", CPF_DIGITOS, "custo")
        termo = self._termo(resposta)
        # alguém cancelou por outro caminho antes de o papel chegar
        multas = len(self._multas(vinculo))
        vinculo.sudo().gz_cancelar_contrato("Pelo Odoo")
        multas_odoo = len(self._multas(vinculo))
        # O2A (C7/BUG-04, onda 2): o cancelamento por outro caminho ENCERRA o termo de saída ainda
        # por assinar ("Cancelado", com o motivo) — antes ele ficava esperando o papel e só a
        # conferência na assinatura dizia "já está encerrado". O papel já não é anexável.
        termo.invalidate_recordset()
        self.assertEqual(termo.estado, "cancelado")
        self.assertIn("contrato cancelado", termo.gz_rc_saida_resultado or "")
        self.assertLessEqual(multas_odoo - multas, 1, "uma multa só, a do cancelamento pelo Odoo")
        self.assertEqual(len(self._multas(vinculo)), multas_odoo, "nada cobrado de novo")
        self.assertNotEqual(termo.estado, "assinado")

    def test_um_termo_aberto_por_titular(self):
        self._contrato_aprovado()
        _p, resposta = self._salvar("cancelamento", CPF_DIGITOS, "custo")
        self._termo(resposta)
        pagina, segunda = self._salvar("cancelamento", CPF_DIGITOS, "custo")
        self.assertIn("esperando a assinatura", pagina.text)
        self.assertEqual(segunda.status_code, 200)
        self.assertIn("Já existe", segunda.text)

    # ── exclusão ───────────────────────────────────────────────────────
    def test_exclusao_em_papel_tira_o_dependente_sem_multa(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._fora_dos_7_dias()
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        _p, resposta = self._salvar("exclusao", CPF_DIGITOS, "pedido_titular", dep=str(lia.id))
        termo = self._termo(resposta)
        self.assertEqual(termo.dependente_vinculo_ids, lia)
        self.assertNotIn("150,00", str(termo.corpo_renderizado or ""),
                         "a multa da família não aparece na exclusão de um dependente")
        self._anexar(termo)
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        lia.invalidate_recordset()
        vinculo.invalidate_recordset()
        self.assertFalse(lia.ativo)
        self.assertTrue(vinculo.ativo)
        self.assertFalse(self._multas(vinculo))
        self.assertIn("exclusão de Lia Pereira Dias da UC", self.url_open(AREA).text)

    def test_exclusao_de_dependente_de_outra_familia_recusada(self):
        self._contrato_aprovado()
        outro = self.env["gz.clinica.paciente.convenio"].sudo().search(
            [("tipo_titularidade", "=", "dependente")], order="id", limit=1)
        _p, resposta = self._salvar("exclusao", CPF_DIGITOS, "pedido_titular",
                                    dep=str(outro.id + 100000))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Marque quem sai do contrato", resposta.text)

    # ── sistema antigo: só o termo, nenhum cadastro ────────────────────
    def test_sistema_antigo_guarda_os_dados_so_no_termo(self):
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo().with_context(active_test=False)
        antes = (Partner.search_count([]), Vinculo.search_count([]))
        # instalado por -u, o "Modelo padrão" do tipo nasce vazio (noupdate do XML): o modelo do tipo
        self.env.ref("gz_portal_recepcao.tipo_termo_cancelamento_antigo").sudo().modelo_id = False
        pagina = self._buscar("cancelamento", CPF_ANTIGO)
        self.assertIn("Não achamos este CPF", pagina.text)
        _p, resposta = self._salvar("cancelamento", CPF_ANTIGO, "mudou", nome="Joana Antiga Silva",
                                    uc="555666777", pessoa=["Pedro Antigo Silva"])
        termo = self._termo(resposta)
        self.assertEqual(termo.tipo_id,
                         self.env.ref("gz_portal_recepcao.tipo_termo_cancelamento_antigo"))
        self.assertFalse(termo.vinculo_id)
        self.assertEqual(termo.gz_rc_saida_antigo["titular_nome"], "Joana Antiga Silva")
        self.assertIn("Joana Antiga Silva", str(termo.corpo_renderizado or ""))
        self.assertIn("555666777", str(termo.corpo_renderizado or ""))
        self.assertEqual((Partner.search_count([]), Vinculo.search_count([])), antes,
                         "nenhum contato nem vínculo criado")
        self._anexar(termo)
        self.assertEqual(termo.estado, "assinado")
        self.assertIn("cancelamento da UC 555666777", self.url_open(AREA).text)

    def test_cpf_de_outra_unidade_nao_mostra_nada(self):
        outra = self.env["res.company"].sudo().create({"name": "Outra Unidade FR14"})
        self.env["res.partner"].sudo().create({"name": "Fulana De Outra Unidade",
                                               "vat": CPF_ANTIGO, "company_id": outra.id})
        pagina = self._buscar("cancelamento", CPF_ANTIGO)
        self.assertIn(TEXTO_OUTRA_UNIDADE, pagina.text)
        self.assertNotIn("Fulana", pagina.text)
        self.assertNotIn("Não achamos este CPF", pagina.text, "nada de criar um segundo cadastro")

    # ── a chave global ─────────────────────────────────────────────────
    def test_eletronica_desligada_recusa_o_envio(self):
        self._contrato_aprovado()
        pagina, resposta = self._salvar("cancelamento", CPF_DIGITOS, "custo", modo="eletronica")
        self.assertNotIn("Enviar para assinar no celular", pagina.text)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("assinatura eletrônica destes termos está desligada", resposta.text)
        self.assertFalse(self.env["gz.contrato"].sudo().search([("gz_rc_saida", "!=", False)]))

    def test_editar_contrato_com_exclusao_e_a_chave_desligada_vai_para_o_papel(self):
        # FR15 (dono, 26/10): a exclusão voltou ao Editar; com a chave desligada, é em papel
        vinculo = self._contrato_aprovado().titular_vinculo_id
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        self.assertTrue(form["exclusao_aqui"])
        self.assertTrue(form["exclusao_em_papel"])
        html = self.url_open(AREA + "/editar/%d" % vinculo.id).text
        self.assertIn("Tirar dependente", html)  # O4A: glossário
        _h, revisao, _c = self._editar(vinculo, confirmar=False, ex={0: {"sai": "pedido_titular"}})
        self.assertIn("papel, aqui na unidade", revisao.text)

    def test_mudar_a_chave_fica_registrado(self):
        Log = self.env["gz.recepcao.log"].sudo()
        config = self.env["res.config.settings"].create({"gz_rc_saida_eletronica": True})
        config.execute()
        self.assertEqual(self.env["ir.config_parameter"].sudo().get_param(PARAMETRO_ELETRONICA),
                         "True")
        self.assertTrue(Log.search([("ato", "=", "mudou_saida_eletronica"),
                                    ("campo", "=", "ligada")]))

    # ── a porta ────────────────────────────────────────────────────────
    def test_termo_que_nao_e_de_saida_da_404(self):
        pedido = self._contrato_aprovado()
        adesao = pedido._gz_termos_todos()[:1]
        self.assertTrue(adesao)
        with mute_logger("odoo.http"):
            self.assertEqual(self.url_open(SAIDA + "/%d" % adesao.id).status_code, 404)
            self.assertEqual(self.url_open(SAIDA + "/%d/pdf" % adesao.id).status_code, 404)
