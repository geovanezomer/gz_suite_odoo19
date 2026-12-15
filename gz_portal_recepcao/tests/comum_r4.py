# -*- coding: utf-8 -*-
"""O cenário dos testes do R4 (FR4): o do R3 (o contrato do balcão, aprovado na área, a PESSOA que
assina no celular dela) mais o "Editar contrato" com a UC, a foto da conta nova e o "sai do
contrato" dos dependentes, e o gestor responsável pela unidade (quem recebe as tarefas).

Funções e classes aqui NÃO são testes (o carregador do Odoo só roda as classes dos arquivos
`test_*`)."""
import base64

from odoo.tests import new_test_user
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, FORM_CONFIRMAR, campos, formulario, jpeg
from .comum_r3 import _R3

UC_ATUAL = "123456789"
UC_NOVA = "987654321"


class _R4(_R3):

    def setUp(self):
        super().setUp()
        self.gestor = new_test_user(
            self.env, login="gestor_r4", name="Gustavo Gestor",
            email="gustavo.gestor@convsul.test",
            groups="base.group_user,gz_clinica.group_gestor",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        self.unidade.sudo().gz_adesao_responsavel_ids = [(6, 0, self.gestor.ids)]
        # FR14: a exclusão pelo "Editar contrato" (eletrônica) só existe com a chave global ligada;
        # os testes do R4 a exercitam (os da FR14 desligam de novo, o padrão do dono).
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal_recepcao.saida_eletronica", "True")
        # Onda 1 (P1): o convênio do balcão é a cooperativa (os cinco de produção são): a regra "um
        # titular por UC" do núcleo vale pela chave da UC, que só existe no convênio por UC.
        self.coop.sudo().is_cooperativa = True

    def _contrato_aprovado(self):
        pedido = self._cadastro_assinado()
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""), resposta.text[-800:])
        return pedido

    def _familia(self, vinculo):
        return vinculo._gz_vinculos_familia(vinculo.paciente_id, vinculo.convenio_id)

    def _editar(self, vinculo, confirmar=True, foto=False, **mudar):
        """Revisar → confirmar o Editar contrato pela página. `ex` {posição: {campo: valor}} (os
        dependentes de hoje; "sai" = o motivo), `novos` [{...}], o resto vai no titular (inclusive
        `uc` e `conta_no_nome`). Devolve (formulário, revisão, confirmação ou None). Só confirma
        quando a revisão traz o formulário que confirma (`FORM_CONFIRMAR`; com papel obrigatório,
        o "imprimir para assinar"), e manda o que o navegador mandaria dele (`campos`) com
        `etapa=confirmar`."""
        caminho = AREA + "/editar/%d" % vinculo.id
        html, csrf, ato, versao = self._form(caminho)
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        dados = dict(form["titular"], sem_email="", csrf_token=csrf, ato=ato, versao=versao,
                     etapa="revisar")
        dados.pop("motivo_email", None)
        dados.update({k: v for k, v in mudar.items() if k not in ("ex", "novos")})
        deps = mudar.get("ex") or {}
        dados["ex_vid"] = [str(d["vid"]) for d in form["dependentes"]]
        for campo in ("nome", "data_nascimento", "cpf", "nome_mae", "nome_pai", "sai"):
            dados["ex_%s" % campo] = [deps.get(i, {}).get(campo, d.get(campo) or "")
                                      for i, d in enumerate(form["dependentes"])]
        for item in mudar.get("novos") or []:
            for campo, valor in item.items():
                dados.setdefault("dep_%s" % campo, []).append(valor)
        arquivos = {"foto_conta": ("nova.jpg", base64.b64decode(jpeg((90, 10, 10))),
                                   "image/jpeg")} if foto else None
        with mute_logger(*SILENCIO):
            revisao = self.url_open(caminho, data=dados, files=arquivos)
        form = formulario(revisao.text, FORM_CONFIRMAR) if confirmar else None
        if form is None:
            return html, revisao, None
        envio = dict(campos(form), etapa="confirmar")
        with mute_logger(*SILENCIO):
            confirmacao = self.url_open(caminho, data=envio, allow_redirects=False)
        return html, revisao, confirmacao

    def _pedido_do_vinculo(self, vinculo):
        return self.env["gz.clinica.adesao"].sudo().search(
            [("titular_vinculo_id", "=", vinculo.id), ("tipo", "=", "inclusao")],
            order="id desc", limit=1)
