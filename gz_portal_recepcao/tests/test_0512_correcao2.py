# -*- coding: utf-8 -*-
"""Correção 2 da obra 0512 (reauditoria 0512a, decisões Q63–Q65 do dono), balcão.

* RA-1 (ARQ-Q60): a recusa da saída barrada é a frase ÚNICA do núcleo (`_gz_recusa_saida`) também
  nas duas telas mais usadas — a "Saída" (FR14, exclusão pelo titular) e o "Editar contrato" — e
  no salvar da saída. Vermelho no 908dc1d: "Não sai por aqui (…)", "Para tirar do contrato:
  procure o gestor (…)" e "… não sai por aqui: …".
* Q65: a saída assinada pelo PRÓPRIO dependente adulto (o "Sair do convênio (assinado por ele)" e
  o "Virar titular") exige o CPF dele antes do termo: a janela pede o CPF (e a foto do documento,
  a regra do "Completar CPF"), e o núcleo do termo recusa sem CPF. Vermelho no 908dc1d: o termo
  nascia com o "CPF" em branco.
* RA-10: só as frases do "Desfazer a saída" (a chave própria da prévia do núcleo) ganham o aviso
  com o link "Saída por engano"; outro aviso do núcleo não. Vermelho no 908dc1d: o balcão copiava
  todos os `avisos`.

Rodar: --test-tags gz_0512_corr2
"""
import re
from unittest.mock import patch

from markupsafe import escape

from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, valor
from .test_0512_integ import _Integ
from .test_o4a_porta import _erros

CPF_NOVO = _cpf("123987456")


@tagged("post_install", "-at_install", "gz_0512_corr2", "gz_portal_recepcao")
class TestRecusaUnicaNasTelas(_Integ, HttpCase):

    def setUp(self):
        super().setUp()
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_inicio_contrato = "
                            "CURRENT_DATE WHERE id = %s", (self.davi.id,))
        self.davi.invalidate_recordset()
        self.recusa = self.davi.sudo()._gz_recusa_saida()
        self.assertIn("Procure o gestor da unidade", self.recusa, "cenário: permanência própria")

    def test_ra1_tela_da_saida_mostra_a_frase_do_nucleo(self):
        cpf = "".join(c for c in self.vinculo.paciente_id.vat if c.isdigit())
        html = self._postar(AREA + "/saida", {"etapa": "buscar", "tipo": "exclusao",
                                              "cpf": cpf}).text
        self.assertIn(str(escape(self.recusa)), html)
        self.assertNotIn("Não sai por aqui", html)

    def test_ra1_editar_contrato_mostra_a_frase_do_nucleo(self):
        html = self._abrir(AREA + "/editar/%d" % self.vinculo.id)
        self.assertIn(str(escape(self.recusa)), html)
        self.assertNotIn("Para tirar do contrato: procure o gestor", html)

    def test_ra1_salvar_a_saida_levanta_a_frase_do_nucleo(self):
        Saida = self.env["gz.recepcao.saida"].sudo()
        achado = dict(Saida._gz_dados_titular(self.unidade, "exclusao", self.vinculo.sudo()),
                      tipo="exclusao")
        with self.assertRaises(UserError) as erro:
            Saida._gz_criar_do_titular(self.unidade, achado, "teste", [self.davi.id])
        self.assertEqual(erro.exception.args[0], self.recusa)


@tagged("post_install", "-at_install", "gz_0512_corr2", "gz_portal_recepcao")
class TestCpfDeQuemAssinaAPropriaSaida(_Integ, HttpCase):

    def setUp(self):
        super().setUp()
        self.env.cr.execute("UPDATE res_partner SET vat = NULL WHERE id = %s",
                            (self.davi.paciente_id.id,))
        self.davi.paciente_id.invalidate_recordset()
        self.assertFalse(self.davi.paciente_id.vat, "cenário: o dependente adulto sem CPF")
        self.antes = self._termos_do_davi(todos=True)

    def _termos_do_davi(self, todos=False):
        """Os termos com o Davi gerados NESTE teste (o da adesão da família já existe)."""
        termos = self.env["gz.contrato"].sudo().search([
            ("dependente_vinculo_ids", "in", self.davi.ids)])
        return termos if todos else termos - self.antes

    def _postar_com_foto(self, caminho, dados):
        html = self._abrir(caminho)
        dados = dict(dados, csrf_token=valor(html, "csrf_token"), ato=valor(html, "ato"),
                     **({"versao": valor(html, "versao")} if valor(html, "versao") else {}))
        with mute_logger(*SILENCIO):
            return self.url_open(caminho, data=dados, files={"foto": self._foto((10, 90, 90))},
                                 allow_redirects=False)

    def test_q65_janela_pede_o_cpf_e_sem_ele_nao_ha_termo(self):
        Porta = self.env["gz.recepcao.familia"].with_user(self.recep).sudo()  # E5: a prévia do motor é da recepção
        for janela in (Porta._gz_janela_sair_proprio, Porta._gz_janela_virar_titular):
            with self.subTest(janela=janela.__name__):
                dados = janela(self.unidade, self.vinculo, self.davi)
                self.assertFalse(dados["recusa"], dados["recusa"])
                self.assertTrue(dados["pede_cpf"])
        self.assertIn("data-gz-pede-cpf", self._abrir(self._janela(self.davi)))
        resposta = self._postar(self._janela(self.davi), {"conferiu": "1"})
        self.assertNotEqual(resposta.status_code, 303, "sem o CPF, o termo não nasce")
        self.assertFalse(self._termos_do_davi())

    def test_q65_com_o_cpf_e_a_foto_o_termo_leva_o_cpf(self):
        resposta = self._postar_com_foto(self._janela(self.davi),
                                         {"conferiu": "1", "cpf": CPF_NOVO})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        termo = self.env["gz.contrato"].sudo().browse(numero)
        pessoa = self.davi.paciente_id.sudo()
        pessoa.invalidate_recordset()
        self.assertEqual("".join(c for c in pessoa.vat or "" if c.isdigit()),
                         "".join(c for c in CPF_NOVO if c.isdigit()))
        contratante = termo.parte_ids.filtered(lambda p: p.papel == "contratante")
        self.assertEqual(contratante.partner_id, pessoa)
        self.assertEqual(contratante.documento, pessoa.vat, "o termo leva o CPF de quem assina")

    def test_q65_virar_titular_tambem_pede_o_cpf(self):
        caminho = AREA + "/familia/%d/virar_titular/%d" % (self.vinculo.id, self.davi.id)
        resposta = self._postar(caminho, {"conferiu": "1"})
        self.assertNotEqual(resposta.status_code, 303)
        self.assertFalse(self._termos_do_davi())

    def test_q65_o_nucleo_do_termo_recusa_sem_cpf(self):
        """O termo do dependente nasce no `gz_contratos_clinica` — a regra vale em todo canal."""
        Saida = self.env["gz.recepcao.saida"].sudo()
        achado = dict(Saida._gz_dados_titular(self.unidade, "exclusao", self.vinculo.sudo()),
                      tipo="exclusao")
        with self.assertRaises(UserError) as erro:
            Saida._gz_criar_do_titular(self.unidade, achado, "teste", [self.davi.id],
                                       assina_dependente=True)
        self.assertIn("CPF", erro.exception.args[0])
        self.assertFalse(self._termos_do_davi())


@tagged("post_install", "-at_install", "gz_0512_corr2", "gz_portal_recepcao")
class TestDesfazerSaidaChavePropria(_Integ, HttpCase):

    def test_ra10_outro_aviso_do_nucleo_nao_vira_desfazer_saida(self):
        Vinc = type(self.env["gz.clinica.paciente.convenio"])
        original = Vinc._gz_previa_alteracao

        def com_aviso(registro, mudancas):
            previa = original(registro, mudancas)
            previa["avisos"] = list(previa.get("avisos") or []) + ["Aviso novo do núcleo."]
            return previa

        Editar = self.env["gz.recepcao.editar"].with_user(self.recep)
        form = Editar._gz_form(self.vinculo)
        titular = {c: str(v or "") for c, v in form["titular"].items()}
        existentes = [dict({c: str(d.get(c) or "") for c in (
            "nome", "data_nascimento", "cpf", "nome_mae", "nome_pai", "sai")}, vid=str(d["vid"]))
            for d in form["dependentes"]]
        novos = [{"nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02",
                  "parentesco": "filho", "cpf": "", "nome_mae": "Rosa Pereira Dias",
                  "nome_pai": "Não declarado"}]
        with patch.object(Vinc, "_gz_previa_alteracao", com_aviso):
            previa = Editar._gz_previa(self.vinculo, self.unidade, titular, existentes, novos,
                                       None)
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertNotIn("desfazer_saida", previa, "o aviso novo não ganha o link do engano")
