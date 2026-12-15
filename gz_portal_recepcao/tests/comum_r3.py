# -*- coding: utf-8 -*-
"""O cenário dos testes do R3 (FR3): os termos REAIS do autoatendimento (`_M2`), o Contrato de
Dependentes da área (R2) para nascer o pedido, a PESSOA que assina no celular dela (outra sessão,
o código no celular do pedido) e a recepcionista que corrige, devolve ou edita.

Funções e classes aqui NÃO são testes (o carregador do Odoo só roda as classes dos arquivos
`test_*`)."""
import base64
import re

from odoo.tests import new_test_user
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_clinica_adesao.tests.test_cadastro_titular import DADOS_TITULAR
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO, _M2

from .comum import AREA, FORM_CONFIRMAR, NAVEGADOR, arvore, campos, formulario, jpeg, senha, valor

NOVO = AREA + "/contrato/novo"
CPF = "390.533.447-05"
CPF_DIGITOS = "39053344705"
CELULAR = "(48) 99123-4567"
CELULAR_DA_PESSOA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126.0 Mobile Safari"
DAVI_CPF = _cpf("915851260")


class _R3(_M2):

    def setUp(self):
        super().setUp()
        self.unidade.write({"gz_rc_ligada": True, "gz_adesao_nome_unidade": "Convsul Teste"})
        self.recep = new_test_user(
            self.env, login="rc_r3", name="Rosana Corrige",
            groups="base.group_portal,gz_portal_recepcao.group_recepcao_contratos",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        self.recep2 = new_test_user(
            self.env, login="rc_r3_b", name="Bia Segunda",
            groups="base.group_portal,gz_portal_recepcao.group_recepcao_contratos",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        plano = self.env["gz.clinica.plano.comercial"].sudo().search(
            [("convenio_id", "=", self.coop.id)], limit=1)
        plano.with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"multa_modelo": "fixa", "multa_valor_fixo": 150.0})
        self._como(self.recep)

    # ── sessões ─────────────────────────────────────────────────────────
    def _como(self, usuario):
        self.opener.cookies.clear()
        self.authenticate(usuario.login, senha(usuario))
        self.opener.headers["User-Agent"] = NAVEGADOR

    def _como_pessoa(self, trecho="/adesao/r/"):
        """A PESSOA, no celular dela: abre o link mais novo que chegou ao celular do pedido."""
        self._rodar_fila()
        textos = [t for f, t in self.enviados if trecho in t and "991234567" in re.sub(r"\D", "", f)]
        self.assertTrue(textos, "nenhum link chegou ao celular da pessoa")
        link = re.search(r"/adesao/r/\S+", textos[-1]).group(0).rstrip(".")
        self.opener.cookies.clear()
        self.authenticate(None, None)
        self.opener.headers["User-Agent"] = CELULAR_DA_PESSOA
        self.url_open(link)
        return textos[-1]

    def _assinar_como_pessoa(self, pedido, codigo_novo=True):
        """Pede o termo, confirma o código (no celular do pedido) e assina. Devolve o "revisar"
        (a tela "Revise e assine") que a página recebeu."""
        x = self._rpc("/adesao/api/pedido/assinar")
        self.assertTrue(x["ok"], x)
        r = self._assinar()
        if r.get("codigo"):
            self.assertTrue(codigo_novo, "pediu código sem precisar")
            self.assertTrue(self._rpc("/adesao/api/assinar_codigo_enviar")["ok"])
            self.assertTrue(self._rpc("/adesao/api/assinar_codigo", codigo=self._codigo())["ok"])
            r = self._assinar()
        else:
            self.assertFalse(codigo_novo, "assinou o termo corrigido sem um código novo")
        self.assertTrue(r["ok"], r)
        pedido.invalidate_recordset()
        return x["revisar"]

    # ── o Contrato de Dependentes da área (o pedido nasce por ele) ───────
    def _dados(self, **extra):
        dados = {
            "convenio": str(self.coop.id), "cpf": CPF, "celular": CELULAR,
            "nome": DADOS_TITULAR["nome"], "nascimento": DADOS_TITULAR["nascimento"], "sexo": "M",
            "email": "carlos@example.com", "sem_email": "", "motivo_email": "",
            "cep": DADOS_TITULAR["cep"], "endereco": DADOS_TITULAR["endereco"],
            "numero": DADOS_TITULAR["numero"], "complemento": "", "bairro": DADOS_TITULAR["bairro"],
            "cidade": DADOS_TITULAR["cidade"], "uf": "SC", "uc": "123456789",
            "tipo_documento": "cnh", "revisado": "1",
            "dep_nome": ["Lia Pereira Dias", "Davi Pereira Dias"],
            "dep_data_nascimento": ["2016-05-10", "1999-03-02"],
            "dep_parentesco": ["filho", "filho"], "dep_cpf": ["", DAVI_CPF],
            "dep_nome_mae": ["Rosa Pereira Dias", "Rosa Pereira Dias"],
            "dep_nome_pai": ["Não declarado", "Não declarado"]}
        dados.update(extra)
        return dados

    def _enviar(self, dados=None, fotos=True):
        html = arvore(self.url_open(NOVO).text)
        dados = dict(dados if dados is not None else self._dados())
        dados["csrf_token"], dados["ato"] = valor(html, "csrf_token"), valor(html, "ato")
        self.assertTrue(dados["csrf_token"] and dados["ato"],
                        "o Contrato novo veio sem o formulário")
        arquivos = {"foto_conta": ("conta.jpg", base64.b64decode(jpeg((200, 200, 200))),
                                   "image/jpeg"),
                    "foto_documento": ("doc.jpg", base64.b64decode(jpeg((10, 200, 10))),
                                       "image/jpeg")} if fotos else None
        with mute_logger(*SILENCIO):
            return self.url_open(NOVO, data=dados, files=arquivos, allow_redirects=False)

    def _pedido(self, cpf=CPF_DIGITOS):
        return self.env["gz.clinica.adesao"].sudo().search([("cpf", "=", cpf)], order="id desc",
                                                           limit=1)

    def _cadastro_assinado(self, dados=None):
        """O pré-cadastro pela área, assinado pela pessoa no celular dela, na conferência."""
        resposta = self._enviar(dados)
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        pedido = self._pedido()
        self._como_pessoa()
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertEqual(pedido.estado, "pendente")
        self._como(self.recep)
        return pedido

    # ── formulários da área ────────────────────────────────────────────
    def _form(self, caminho):
        """(html, csrf, código de ato, versão) da página (os primeiros, na ordem da página)."""
        html = self.url_open(caminho).text
        pagina = arvore(html)
        csrf = valor(pagina, "csrf_token")
        self.assertTrue(csrf, "a página não trouxe o formulário: %s" % html[-800:])
        return html, csrf, valor(pagina, "ato") or "", valor(pagina, "versao", vazio=True) or ""

    def _corrigir_dados(self, pedido, html=None, **mudar):
        """O formulário "Corrigir" como a página monta (os campos de hoje), com `mudar`."""
        acao = self.env["gz.recepcao.acao"].with_company(pedido.company_id)
        form = acao._gz_corrigir_form(pedido)
        dados = dict(form["titular"])
        dados.update({k: v for k, v in mudar.items() if not k.startswith("dep")})
        deps = mudar.get("deps") or {}
        dados["dep_id"] = [str(d["id"]) for d in form["dependentes"]]
        for campo in ("nome", "data_nascimento", "cpf"):
            dados["dep_%s" % campo] = [deps.get(i, {}).get(campo, d[campo] or "")
                                       for i, d in enumerate(form["dependentes"])]
        return dados

    def _corrigir(self, pedido, como="documento", foto=None, confirmar=True, versao=None,
                  **mudar):
        """Revisar → confirmar a correção pela página. Devolve (resposta da revisão, resposta da
        confirmação ou None). Só confirma quando a revisão traz o formulário que confirma
        (`FORM_CONFIRMAR`), e manda o que o navegador mandaria dele (`campos`)."""
        caminho = AREA + "/pedido/%d/corrigir" % pedido.id
        _html, csrf, ato, versao_pagina = self._form(caminho)
        dados = self._corrigir_dados(pedido, **mudar)
        dados.update(csrf_token=csrf, ato=ato, versao=versao or versao_pagina, como=como,
                     etapa="revisar")
        arquivos = {"foto_conta": ("nova.jpg", base64.b64decode(jpeg((90, 10, 10))),
                                   "image/jpeg")} if foto else None
        with mute_logger(*SILENCIO):
            revisao = self.url_open(caminho, data=dados, files=arquivos)
        form = formulario(revisao.text, FORM_CONFIRMAR) if confirmar else None
        if form is None:
            return revisao, None
        confirmar_dados = dict(campos(form), etapa="confirmar")
        with mute_logger(*SILENCIO):
            confirmacao = self.url_open(caminho, data=confirmar_dados, allow_redirects=False)
        pedido.invalidate_recordset()
        return revisao, confirmacao

    def _aprovar_na_area(self, pedido):
        _html, csrf, ato, versao = self._form(AREA + "/pedido/%d" % pedido.id)
        dados = {"csrf_token": csrf, "ato": ato, "versao": versao,
                 "uc4": re.sub(r"\D", "", pedido.t_uc)[-4:]}
        dados.update({"c%d" % n: "sim" for n in (1, 2, 3, 5, 6)})
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/aprovar" % pedido.id, data=dados,
                                     allow_redirects=False)
        pedido.invalidate_recordset()
        return resposta
