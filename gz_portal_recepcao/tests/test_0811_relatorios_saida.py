# -*- coding: utf-8 -*-
"""Obra 0811 · REL (revisão, Important 1): as regras dos relatórios de SAÍDA que vão a terceiro —
cada ramo com o seu teste (vermelho num mutante óbvio do ramo).

(a) falecimento → "Saída da família" (CD-8/Q-REL-3: a causa nunca sai);
(b) "Passou para outra família", "Informado pela cooperativa" (Q-REL-2); a "Idade máxima do plano"
    saiu (obra 0512, Q48): o `saida_idade` antigo é tolerado e não dá mais o motivo;
(c) o termo do SISTEMA ANTIGO na linha e no pacote (o papel anexado, `_papel`; parecer teste 11);
(d) Q-REL-8: o "Sim" do relatório de saída marca o lembrete "avise a cooperativa" do termo da FR14, e o
    "Desfazer" devolve (parecer teste 13);
(e) saída de outro convênio / outra unidade não aparece na Exclusão nem no Cancelamento (teste 14);
(f) "já constou em relatório enviado em dd/mm" só depois do "Sim" (Q-REL-7, ENG-REL-3);
e (Minor 2) a linha do cancelamento usa o vínculo DO EVENTO (a UC certa); EXCEÇÕES: a saída desfeita
pelo administrador (`anulacao_ids`) não aparece."""
import base64
import io
import re
import zipfile
from datetime import date, timedelta

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO
from odoo.addons.gz_contratos.tests.test_v5_papel_completo import imagens_da, paginas_do, termo_pdf

from .comum import AREA, ATO, CSRF, GRUPO, jpeg, valor, codigo_da_folha
from .comum_r3 import CPF_DIGITOS
from .comum_r4 import _R4
from .test_0811_relatorios import CenarioRelatorios, _cpf_formatado
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

REL = AREA + "/relatorio"
SAIDA = AREA + "/saida"
CPF_ANTIGO = _cpf("731846205")


def _linha(linhas, titular):
    achadas = [linha for linha in linhas if linha["titular"] == titular]
    assert len(achadas) == 1, (titular, [linha["titular"] for linha in linhas])
    return achadas[0]


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestRelatoriosSaidaRegras0811(CenarioRelatorios, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_relatorios()

    def _linhas(self, tipo, unidade=None, convenio=None):
        hoje = self.u1._gz_hoje()
        return self.env["gz.recepcao.relatorio"]._gz_linhas(
            unidade or self.u1, convenio or self.coop1, hoje - timedelta(days=6), hoje, tipo=tipo,
            com_qr=False)

    # (a) ─────────────────────────────────────────────────────────────────
    def test_falecimento_sai_como_saida_da_familia(self):
        titular, _v, (dep,) = self._familia_rel("Olga Luto Fontana", "723456789", "3099000099",
                                                ["Caio Luto Fontana"])
        # obra 0811 (N1a): `falecido` só pelos botões do gestor — o ARRANJO grava com a marca
        dep.paciente_id.sudo().with_context(gz_falecimento=marca_do_servidor()).write(
            {"falecido": True})
        self._evento_rel(dep, titular, "exclusao", motivo="Falecimento em 01/11 (certidão 123)")
        self.assertEqual(_linha(self._linhas("exclusao"), "Olga Luto Fontana")["c6"],
                         "Saída da família")
        for texto in (self._pagina("exclusao"), self._baixar("exclusao").text):
            self.assertIn("Saída da família", texto)
            self.assertNotIn("alecimento", texto)
            self.assertNotIn("certidão", texto)

    # EXCEÇÕES (gz_clinica): a saída desfeita pelo administrador não vai ao relatório ───────
    def test_saida_desfeita_nao_aparece(self):
        titular, _v, (dep,) = self._familia_rel("Rita Engano Prado", "724456789", "3099000199",
                                                ["Beto Engano Prado"])
        saida = self._evento_rel(dep, titular, "exclusao")
        self.assertTrue(_linha(self._linhas("exclusao"), "Rita Engano Prado"))
        # o que o `gz_desfazer_saida` do núcleo grava: o evento `exclusao_anulada` ligado à saída
        self.env["gz.clinica.vinculo.evento"].sudo().create({
            "vinculo_id": dep.id, "paciente_id": dep.paciente_id.id, "titular_id": titular.id,
            "convenio_id": self.coop1.id, "tipo": "exclusao_anulada",
            "evento_anulado_id": saida.id, "motivo": "Saída desfeita (teste)"})
        self.assertTrue(saida.anulacao_ids)
        nomes = [linha["titular"] for linha in self._linhas("exclusao")]
        self.assertNotIn("Rita Engano Prado", nomes)
        self.assertNotIn("Rita Engano Prado", self._pagina("exclusao"))

    # (b) ─────────────────────────────────────────────────────────────────
    def test_idade_outra_familia_e_cooperativa(self):
        # obra 0512 (Q48): a idade máxima saiu do sistema. Um "saida_idade" ANTIGO ao lado da
        # exclusão (não há nenhum na produção) não derruba o relatório nem dá o motivo
        idade, _v, (neto,) = self._familia_rel("Ivo Idade Bez", "823456789", "3088000088",
                                               ["Neto Idade Bez"])
        self._evento_rel(neto, idade, "exclusao")
        antigo = "saida_idade" in dict(
            self.env["gz.clinica.vinculo.evento"]._fields["tipo"].selection)
        if antigo:
            self._evento_rel(neto, idade, "saida_idade")
        # troca de família: a exclusão da família antiga + a inclusão do mesmo vínculo na nova
        antiga, _v, (filha,) = self._familia_rel("Ana Antiga Rocha", "923456789", "3077000077",
                                                 ["Bia Troca Rocha"])
        nova = self.env["res.partner"].create({"name": "Nova Família Rocha", "is_paciente": True,
                                               "data_nascimento": NASCIMENTO_ADULTO})
        self._evento_rel(filha, antiga, "exclusao")
        self._evento_rel(filha, nova, "inclusao")
        # a remessa da cooperativa: o motivo dela (texto livre) não sai; sai o rótulo fixo
        coop, vinc_coop, _f = self._familia_rel("Caio Remessa Netto", "133456789", "3066000066", [])
        self._evento_rel(vinc_coop, coop, "cancelamento",
                         motivo="Cancelado pela cooperativa (remessa 11/2026): débito recusado")
        exclusoes = self._linhas("exclusao")
        self.assertEqual(_linha(exclusoes, "Ivo Idade Bez")["c6"], "Registrado pelo gestor")
        self.assertNotIn("Idade máxima", self._pagina("exclusao"))
        self.assertEqual(_linha(exclusoes, "Ana Antiga Rocha")["c6"], "Passou para outra família")
        self.assertEqual(_linha(self._linhas("cancelamento"), "Caio Remessa Netto")["c6"],
                         "Informado pela cooperativa")
        html = self._pagina("cancelamento")
        self.assertIn("Informado pela cooperativa", html)
        self.assertNotIn("débito recusado", html)

    # (e) ─────────────────────────────────────────────────────────────────
    def test_outro_convenio_e_outra_unidade_nao_aparecem(self):
        coop2 = self.dados[self.u2.id]["coop"]
        fora, _v, (dep,) = self._familia_rel("Fábio Fora Brv", "233456789", "3055000055",
                                             ["Duda Fora Brv"], coop=coop2)
        self._evento_rel(dep, fora, "exclusao", coop=coop2)
        fora_c, vinc_c, _f = self._familia_rel("Gil Fora Brv", "333456789", "3044000044", [],
                                               coop=coop2)
        self._evento_rel(vinc_c, fora_c, "cancelamento", coop=coop2)
        for tipo in ("exclusao", "cancelamento"):
            titulares = [linha["titular"] for linha in self._linhas(tipo)]
            self.assertNotIn("Fábio Fora Brv", titulares)
            self.assertNotIn("Gil Fora Brv", titulares)
            # nem pelo convênio forjado no endereço
            html = self.url_open("%s?relatorio=%s&periodo=7&convenio=%d" % (REL, tipo,
                                                                            coop2.id)).text
            self.assertNotIn("Fora Brv", html)
        # a unidade dona vê as dela, e não as da ALF (o controle positivo)
        self._entrar(self.recep[self.u2.id])
        html = self.url_open(REL + "?relatorio=exclusao&periodo=7").text
        self.assertIn("Fábio Fora Brv", html)
        self.assertNotIn("Rogério Saída Lemos", html)
        self.assertIn("Gil Fora Brv", self.url_open(REL + "?relatorio=cancelamento&periodo=7").text)

    # (f) ─────────────────────────────────────────────────────────────────
    def test_ja_constou_so_depois_do_sim(self):
        selo = "já constou em relatório enviado em %s" % self.u1._gz_hoje().strftime("%d/%m")
        # o "Enviado" antigo (do download de antes da obra) não é envio confirmado
        self.env["gz.recepcao.cooperativa"]._gz_garantir(self.u1, self.ev_exclusao).sudo().write(
            {"enviado_em": fields.Datetime.now()})
        self.assertNotIn("já constou", self._baixar("exclusao").text)
        self.assertNotIn("já constou", self._baixar("exclusao").text, "baixar não é enviar")
        self._responder(self._exportacoes()[-1], "sim", "exclusao")
        self.assertIn(selo, self._baixar("exclusao").text)
        # dono (10/11): o "Sim" respondeu os DOIS downloads (o mesmo relatório); o "Desfazer" de
        # qualquer um deles volta os dois (V15)
        respondidas = self._exportacoes().filtered(lambda e: e.resposta == "sim")
        self.assertEqual(len(respondidas), 2)
        self._desfazer(respondidas[-1:])
        self.assertNotIn("já constou", self._baixar("exclusao").text)

    # Minor 3 ────────────────────────────────────────────────────────────
    def test_desfazer_fica_com_o_outro_sim_que_vale(self):
        """Duas pessoas baixaram e confirmaram o mesmo envio: o "Desfazer" da primeira não devolve
        "a enviar" ao que a segunda declarou enviado."""
        colega = new_test_user(self.env, login="rc_rel_colega2", name="Clara Colega",
                               groups="base.group_portal,%s" % GRUPO, company_id=self.u1.id,
                               company_ids=[(6, 0, self.u1.ids)])
        self._baixar("exclusao")
        primeira = self._exportacoes()[-1]
        self._entrar(colega)
        self._baixar("exclusao")
        segunda = self._exportacoes(colega)[-1]
        self._entrar(self.recep1)
        self._responder(primeira, "sim", "exclusao")
        ciclo = self._ciclos(self.ev_exclusao)
        self.assertEqual(ciclo.exportacao_id, primeira)
        self._entrar(colega)
        self._responder(segunda, "sim", "exclusao")
        self._entrar(self.recep1)
        self._desfazer(primeira)
        ciclo.invalidate_recordset()
        self.assertEqual(ciclo.exportacao_id, segunda)
        self.assertEqual(ciclo.enviado_por_id, colega)
        self.assertEqual(ciclo.enviado_em, segunda.respondido_em)

    # Minor 2 ────────────────────────────────────────────────────────────
    def test_cancelamento_usa_o_vinculo_do_evento(self):
        titular, antigo, _f = self._familia_rel("Hugo Duas Ucs", "433456789", "3011111111", [])
        self._evento_rel(antigo, titular, "cancelamento")
        antigo.sudo().with_context(gz_transferencia=MARCA).write({"ativo": False})
        # o mesmo titular voltou (readesão) com OUTRA UC: o vínculo novo é o ativo
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": self.coop1.id,
            "numero_identificacao": "3022222222", "data_adesao": fields.Date.today()})
        self.assertEqual(_linha(self._linhas("cancelamento"), "Hugo Duas Ucs")["uc"],
                         "3011111111")


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestRelatoriosSaidaTermos0811(_R4, HttpCase):
    """(c) e (d) pelo caminho de verdade da FR14: o termo gerado, impresso e anexado em papel."""

    def setUp(self):
        super().setUp()
        # o padrão do dono: a assinatura eletrônica destes termos nasce DESLIGADA
        self.env["ir.config_parameter"].sudo().set_param("gz_portal_recepcao.saida_eletronica",
                                                         "False")
        self.patch(type(self.env["gz.recepcao.desistencia"]), "_gz_prazo",
                   lambda self, unidade, assinatura_em, adesao_em: date(2000, 1, 1))

    # ── apoio (os da FR14 e os do relatório) ───────────────────────────
    def _salvar(self, tipo, cpf, motivo, **extra):
        html = self.url_open(SAIDA).text
        with mute_logger(*SILENCIO):
            pagina = self.url_open(SAIDA, data={"csrf_token": CSRF.search(html).group(1),
                                                "etapa": "buscar", "tipo": tipo, "cpf": cpf})
        dados = {"csrf_token": CSRF.search(pagina.text).group(1),
                 "ato": ATO.search(pagina.text).group(1), "etapa": "salvar", "tipo": tipo,
                 "cpf": cpf, "motivo": motivo}
        dados.update(extra)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA, data=dados, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        return self.env["gz.contrato"].sudo().browse(numero)

    def _anexar(self, termo):
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        dados = {"csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                 "codigo_folha": codigo_da_folha(termo)}
        arquivo = {"arquivo": ("termo.jpg", base64.b64decode(jpeg((20, 90, 20))), "image/jpeg")}
        with mute_logger(*SILENCIO):
            self.url_open(SAIDA + "/%d/anexar" % termo.id, data=dados, files=arquivo,
                          allow_redirects=False)
        termo.invalidate_recordset()
        self.assertEqual(termo.estado, "assinado")

    def _baixar(self, relatorio, formato="pdf"):
        html = self.url_open("%s?relatorio=%s&periodo=7" % (REL, relatorio)).text
        resposta = self.url_open("%s/%s" % (REL, formato), data={
            "csrf_token": CSRF.search(html).group(1), "relatorio": relatorio, "periodo": "7",
            "chave": valor(html, "chave")}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 200, resposta.text[-800:])
        exportacao = self.env["gz.recepcao.exportacao"].sudo().search(
            [("usuario_id", "=", self.recep.id)], order="id desc", limit=1)
        return resposta, exportacao

    def _post_rel(self, caminho, **dados):
        html = self.url_open(REL).text
        return self.url_open(REL + caminho, data=dict(dados, csrf_token=CSRF.search(html).group(1)),
                             allow_redirects=False)

    # (d) ─────────────────────────────────────────────────────────────────
    def test_sim_marca_o_lembrete_do_termo_e_o_desfazer_devolve(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        termo = self._salvar("exclusao", CPF_DIGITOS, "pedido_titular", dep=str(lia.id))
        self._anexar(termo)
        self.assertFalse(termo.gz_rc_saida_coop_em, "o lembrete começa aberto")
        resposta, exportacao = self._baixar("exclusao")
        self.assertIn("Lia Pereira Dias", resposta.text)
        self.assertEqual(exportacao.termo_ids, termo)
        termo.invalidate_recordset()
        self.assertFalse(termo.gz_rc_saida_coop_em, "baixar não avisa a cooperativa")
        self._post_rel("/enviou", exportacao=str(exportacao.id), resposta="sim")
        termo.invalidate_recordset()
        self.assertTrue(termo.gz_rc_saida_coop_em)
        self.assertEqual(termo.gz_rc_saida_coop_por_id, self.recep)
        self.assertIn("desta saída foi marcado",
                      self.url_open(REL + "?relatorio=exclusao&periodo=7").text)
        self._post_rel("/enviou/desfazer", exportacao=str(exportacao.id))
        termo.invalidate_recordset()
        self.assertFalse(termo.gz_rc_saida_coop_em, "o Desfazer devolve o lembrete")
        self.assertFalse(termo.gz_rc_saida_coop_por_id)

    # (c) ─────────────────────────────────────────────────────────────────
    def test_sistema_antigo_na_linha_e_no_pacote(self):
        # o PDF do termo de verdade, com 2 páginas (nos testes o Odoo devolve o HTML do relatório)
        Relatorio = type(self.env["ir.actions.report"])
        original = Relatorio._render_qweb_pdf

        def pdf_do_termo(rel, report_ref, res_ids=None, data=None):
            if report_ref == "gz_contratos.action_report_contrato":
                return termo_pdf(2), "pdf"
            return original(rel, report_ref, res_ids=res_ids, data=data)
        self.patch(Relatorio, "_render_qweb_pdf", pdf_do_termo)
        self.env.ref("gz_portal_recepcao.tipo_termo_cancelamento_antigo").sudo().modelo_id = False
        termo = self._salvar("cancelamento", CPF_ANTIGO, "mudou", nome="Joana Antiga Silva",
                             uc="555666777", pessoa=["Pedro Antigo Silva"])
        self._anexar(termo)
        html = self.url_open(REL + "?relatorio=cancelamento&periodo=7").text
        self.assertIn("Sistema antigo", html)
        self.assertIn("Joana Antiga Silva", html)
        self.assertIn(_cpf_formatado(CPF_ANTIGO), html, "O10: inteiro")
        self.assertIn("555666777", html)
        self.assertIn("Assinado em papel (anexo)", html)
        resposta, exportacao = self._baixar("cancelamento", "pacote")
        self.assertEqual(resposta.headers["Content-Type"], "application/zip")
        pacote = zipfile.ZipFile(io.BytesIO(resposta.content))
        papel = [nome for nome in pacote.namelist() if nome.endswith("_Joana_Antiga_Silva_papel.pdf")]
        self.assertEqual(len(papel), 1, pacote.namelist())
        # V5-PDF: o termo de cancelamento em papel sai COMPLETO (as 2 páginas do termo) e a foto do
        # papel assinado é a última página (no lugar da folha de assinatura)
        paginas = paginas_do(base64.b64encode(pacote.read(papel[0])))
        self.assertEqual(len(paginas), 3)
        self.assertIn("CLAUSULA 1", paginas[0].extract_text())
        self.assertIn("CLAUSULA 2", paginas[1].extract_text())
        self.assertEqual(imagens_da(paginas[-1]), [(64, 48)])
        if "LEIA-ME.txt" in pacote.namelist():
            self.assertNotIn("Joana", pacote.read("LEIA-ME.txt").decode("utf-8"))
        relatorio = [nome for nome in pacote.namelist() if nome.startswith("Relatorio_")][0]
        self.assertIn("555666777", pacote.read(relatorio).decode())
        self.assertEqual(exportacao.termo_ids, termo)
