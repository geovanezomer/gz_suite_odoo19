# -*- coding: utf-8 -*-
"""FM2 (21/10/2026, pacote 2110a): o funil curto do autoatendimento — `decisao_m.md`.

* o convênio (não a cidade) na primeira tela, com o cartão de preço da unidade dele;
* a selfie desligada por padrão, por unidade ("Pedir selfie");
* UM código só: o celular confirmado neste navegador vale para assinar por 30 minutos (condição
  jurídica 1), pela API do `gz_sign` (FM1); outro aparelho, o link do WhatsApp ou a janela vencida
  pedem o código de novo, uma vez;
* assinar antes das fotos; a cópia do PDF pelo WhatsApp com "Não foi você?";
* as fotos depois: [Enviar agora] [Enviar depois] [Levo na recepção]; a aprovação continua exigindo
  os documentos; o estágio "Assinado — aguardando documentos" (CRM e "Contratos parados");
* a medição do funil (etapa e horário de cada tela, sem dado pessoal).

O WhatsApp é SEMPRE simulado. Os termos são reais (no modo de teste o "PDF" sai em HTML e o carimbo
do gz_sign falha e registra — esperado)."""
import json
import os
import re
from datetime import timedelta
from unittest.mock import patch

import odoo.tests

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_contratos_clinica.tests.test_termos import _ligar_termos
try:
    from ..models.funil_curto import CARTAO_PADRAO, formatar_reais, mascarar_cpf
except ImportError:  # o vermelho: a base (m1) ainda não tem o funil curto
    CARTAO_PADRAO = formatar_reais = mascarar_cpf = None
from .test_adesao import _Base
from .test_cadastro_titular import CPF_NOVO, DADOS_TITULAR, _foto, _Pagina

LOG_PDF = "odoo.addons.gz_sign.models.gz_sign_pdf"
SILENCIO = ("odoo.addons.gz_sign.models.gz_sign_pdf", "odoo.addons.gz_sign.models.gz_sign_seguranca",
            "odoo.addons.gz_sign.models.gz_sign_request")
#: FN1 (2110b): o site exige o CPF do dependente
DEP = {"nome": "Lia Pereira Dias", "data_nascimento": "2016-05-10", "parentesco": "filho",
       "sexo": "F", "cpf": "915.851.260-80", "nome_mae": "Rosa Pereira Dias",
       "nome_pai": "Não declarado"}
OUTRO_APARELHO = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari/604.1"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fm2")
class TestM2Unidade(TransactionCase, _Base):
    """As chaves por unidade: selfie e cartão de preço."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.coop = self.vinculo.convenio_id
        self.unidade = self.coop.convenio_company_id

    def _cadastro(self, **vals):
        return self.env["gz.clinica.adesao"].sudo().create(dict({
            "tipo": "cadastro", "estado": "identificada", "cpf": "39053344705",
            "convenio_id": self.coop.id, "company_id": self.unidade.id,
            "celular": "48991234567"}, **vals))

    def test_selfie_desligada_por_padrao_tambem_nas_empresas_que_ja_existiam(self):
        self.assertFalse(self.unidade.gz_adesao_pedir_selfie)
        # a unidade que já existia antes da versão (o ORM preenche a coluna nova)
        for empresa in self.env["res.company"].sudo().search([]):
            with self.subTest(empresa=empresa.name):
                self.assertFalse(empresa.gz_adesao_pedir_selfie)
                self.assertTrue(empresa.gz_adesao_cartao_preco)

    def test_sem_a_chave_a_selfie_nao_e_exigida_em_lugar_nenhum(self):
        pedido = self._cadastro(tipo_documento="cnh")
        self.assertNotIn("foto_selfie", pedido._gz_fotos_exigidas())
        self.assertEqual(pedido._gz_fotos_faltando(), ["foto_conta", "foto_documento"])
        self.assertNotIn("selfie", " ".join(pedido._gz_faltam_documentos()))
        # a página de documentos não oferece a selfie nem quando ela tinha sido pedida antes
        pedido.docs_pedidos = "foto_documento,foto_selfie"
        self.assertEqual(pedido._gz_docs_pedidos_lista(), ["foto_documento"])
        self.assertNotIn("foto_selfie", [i["campo"] for i in pedido._gz_itens_da_pagina(
            ["foto_documento", "foto_selfie"])])
        # o assistente "Pedir documento" não marca nem mostra a selfie
        assistente = self.env["gz.clinica.adesao.pedir.documento"].with_context(
            active_id=pedido.id).create({})
        self.assertFalse(assistente.selfie)
        self.assertFalse(assistente.pedir_selfie)
        # ligada, volta a valer
        self.unidade.gz_adesao_pedir_selfie = True
        pedido.invalidate_recordset()
        self.assertIn("foto_selfie", pedido._gz_fotos_faltando())
        self.assertIn("foto_selfie", [i["campo"] for i in pedido._gz_itens_da_pagina(
            ["foto_selfie"])])

    def test_lembrete_de_documentos_nao_conta_a_selfie_sem_a_chave(self):
        """Só faltando a selfie: com a chave desligada não é candidato (antes ocupava o teto da
        rotina toda hora sem ter lembrete a mandar)."""
        pedido = self._cadastro(tipo_documento="cnh", foto_conta=_foto().split(",")[1],
                                foto_documento=_foto().split(",")[1])
        pedido.write({"estado": "pendente", "documentos_pendentes": False,
                      "primeiro_envio_em": fields.Datetime.now() - timedelta(days=5)})
        self.unidade.write({"gz_adesao_docs_lembrete_horas": 24, "gz_adesao_docs_lembretes_max": 3})
        self.unidade._gz_adesao_mensagens_garantir()
        Adesao = self.env["gz.clinica.adesao"]
        candidatos = [p for p, m in Adesao._gz_lembretes_candidatos(
            self.unidade, fields.Datetime.now(), 50) if m == "documentos_faltam"]
        self.assertNotIn(pedido, candidatos)
        # com a chave ligada, ele é candidato (falta a selfie)
        self.unidade.gz_adesao_pedir_selfie = True
        candidatos = [p for p, m in Adesao._gz_lembretes_candidatos(
            self.unidade, fields.Datetime.now(), 50) if m == "documentos_faltam"]
        self.assertIn(pedido, candidatos)

    def test_cartao_de_preco_com_as_variaveis_e_recusa_a_desconhecida(self):
        self.assertEqual(self.unidade.gz_adesao_cartao_preco, CARTAO_PADRAO)
        texto = self.unidade._gz_adesao_cartao(self.coop)
        self.assertTrue(texto.startswith("R$ 18/mês na conta de luz por dependente."), texto)
        self.unidade.gz_adesao_cartao_preco = "Titular {valor_titular}, cada um {valor_dependente} ({plano})."
        self.assertEqual(self.unidade._gz_adesao_cartao(self.coop),
                         "Titular R$ 36, cada um R$ 18 (Plano Autoatendimento).")
        with self.assertRaisesRegex(ValidationError, r"\{preco\}"):
            self.unidade.gz_adesao_cartao_preco = "Só {preco} por mês"
        self.unidade.gz_adesao_cartao_preco = ""          # em branco: o padrão
        self.assertIn("R$ 18/mês", self.unidade._gz_adesao_cartao(self.coop))
        self.assertEqual(formatar_reais(36.5), "R$ 36,50")
        self.assertEqual(mascarar_cpf("390.533.447-05"), "***.533.447-**")

    def test_o_convenio_sem_cidade_aparece_e_a_cidade_nao_filtra(self):
        self.coop.gz_adesao_cidade_id = False
        self.assertIn(self.coop, self.env["res.partner"]._gz_adesao_convenios())
        self.assertEqual(self.titular._gz_adesao_vinculo_titular(), self.vinculo)

    def test_resumo_em_tres_linhas(self):
        pedido = self._cadastro()
        linhas = pedido._gz_linhas_do_resumo()
        self.assertEqual(len(linhas), 3)
        self.assertIn("R$ 36 por mês", linhas[0])
        self.assertIn("12 meses", linhas[1])
        self.assertIn("sem multa", linhas[2])


class _M2(_Pagina):
    """O site por RPC, com os termos reais."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        _ligar_termos(self.env)
        # O termo do pedido sai pela entrega própria do autoatendimento, mas o gz_sign confere
        # que há um canal: o WhatsApp ligado e "configurado", como em produção (sem e-mail).
        self.env["ir.config_parameter"].sudo().set_param("gz_sign.link_whatsapp", "True")
        provedor = patch.object(type(self.env["gz.sign.request"]), "_gz_whatsapp_configurado",
                                lambda *a, **k: True)
        provedor.start()
        self.addCleanup(provedor.stop)

    def _rpc_ua(self, url, agente, **params):
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": params}),
                          headers={"Content-Type": "application/json", "User-Agent": agente})
        return r.json()["result"]

    def _codigos(self):
        return [t for _f, t in self.enviados if "código Convsul" in t]

    def _ate_revisar(self, dependentes=None):
        """T1 → T2 → T3 → T4: até a tela "Revise e assine" (um código só)."""
        r = self._rpc("/adesao/api/opcoes")
        self.assertIn("convenios", r)
        self.assertNotIn("cidades", r)
        conv = [c for c in r["convenios"] if c["id"] == self.coop.id][0]
        self.assertIn("R$ 18/mês", conv["cartao"])
        self._ate_o_formulario()
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR),
                                  documentos_depois=True)["ok"])
        self.assertTrue(self._rpc("/adesao/api/etapa", etapa="t4")["ok"])
        r = self._rpc("/adesao/api/enviar", dependentes=dependentes if dependentes is not None
                      else [DEP], revisar=True)
        self.assertTrue(r["ok"], r)
        adesao = self._adesao()
        if not adesao.contrato_id.request_id:
            self.skipTest("termo de adesão não configurado nesta base")
        return r, adesao

    def _assinar(self, **kw):
        with mute_logger(*SILENCIO):
            return self._rpc("/adesao/api/assinar_sessao", aceite=True, **kw)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fm2")
class TestM2FunilCurto(_M2, HttpCase):

    def test_um_codigo_so_assina_antes_das_fotos_e_manda_a_copia(self):
        r, adesao = self._ate_revisar()
        revisar = r["revisar"]
        self.assertTrue(revisar["assinar"])
        self.assertTrue(revisar["sessao"], "o código do início vale para assinar")
        self.assertEqual(revisar["cpf"], "***.533.447-**")
        self.assertEqual(len(revisar["linhas"]), 3)
        self.assertIn("titular e 1 dependente", revisar["linhas"][0])
        # o contrato completo, antes de assinar
        pdf = self.url_open("/adesao/termo")
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.headers["Content-Type"], "application/pdf")
        assinatura = adesao.contrato_id.request_id
        self.assertIn("baixado", assinatura.sudo().log_ids.mapped("acao"))
        # sem "Li e concordo", não assina
        self.assertFalse(self._rpc("/adesao/api/assinar_sessao", aceite=False)["ok"])
        r = self._assinar()
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(self._codigos()), 1, "um código só no fluxo inteiro")
        adesao.invalidate_recordset()
        self.assertEqual(adesao.contrato_id.estado, "assinado")
        self.assertEqual(adesao.estado, "pendente")
        self.assertTrue(adesao.aceite_em)
        signatario = assinatura.signatario_ids.filtered(lambda s: s.state == "assinado")
        # FW2: o código foi pelo WhatsApp E pelo e-mail (os dois aceitos)
        self.assertEqual(signatario.autenticacao_previa_metodo, "codigo_whatsapp_email")
        self.assertEqual(signatario.autenticacao_previa_destino, "****4567")
        # as fotos DEPOIS: a tela das fotos vem na resposta
        self.assertTrue(r["fotos"])
        self.assertEqual(r["fotos"]["faltam"], ["foto_conta", "foto_documento"])
        self.assertFalse(r["fotos"]["selfie"])
        # a cópia imediata, com "Não foi você?"
        self._rodar_fila()
        copias = self._textos("foi assinado agora")
        self.assertTrue(copias)
        self.assertRegex(copias[-1], r"/gz/sign/[\w-]+/documento")
        self.assertIn("Não foi você?", copias[-1])
        self.assertIn("o link vale por 30 dias", copias[-1])
        link = re.search(r"https?://\S+/gz/sign/[\w-]+/documento", copias[-1]).group(0)
        self.assertEqual(self.url_open(link[link.index("/gz/sign/"):]).status_code, 200)
        # o estágio do CRM e a aprovação travada sem os documentos
        self.assertEqual(adesao.lead_id.stage_id,
                         self.env.ref("gz_clinica_adesao.crm_estagio_assinado_docs"))
        self.assertEqual(adesao._gz_parado_situacao(), "aguardando_documentos")
        with self.assertRaisesRegex(UserError, "faltam documentos"):
            adesao.action_aprovar()
        # as fotos: cada uma salva na hora; "Enviar agora" avisa a equipe
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={"foto_conta": _foto()})["ok"])
        f = self._rpc("/adesao/api/fotos", dados={"tipo_documento": "cnh",
                                                  "foto_documento": _foto((20, 30, 200))})
        self.assertEqual(f["faltam"], [])
        f = self._rpc("/adesao/api/fotos", dados={}, concluir=True)
        self.assertTrue(f["ok"] and f["tela"])
        adesao.invalidate_recordset()
        self.assertFalse(adesao.documentos_pendentes)
        self.assertEqual(adesao.docs_escolha, "agora")
        self.assertEqual(adesao.lead_id.stage_id,
                         self.env.ref("gz_clinica_adesao.crm_estagio_conferencia"))
        self.assertFalse(adesao._gz_parado_situacao())
        adesao.action_aprovar()
        self.assertEqual(adesao.estado, "concluida")
        # a medição do funil: todas as etapas, sem dado pessoal
        marcas = adesao.funil_marcas
        for etapa in ("t1", "t2", "codigo", "t4", "t5", "assinado", "t6", "documentos", "aprovado"):
            with self.subTest(etapa=etapa):
                self.assertIn(etapa, marcas)
        self.assertEqual(adesao.funil_etapa, "aprovado")
        self.env.flush_all()
        linhas = self.env["gz.clinica.adesao.funil.tela"].sudo().search([("adesao_id", "=", adesao.id)])
        self.assertIn("assinado", linhas.mapped("etapa"))
        self.assertEqual(sum(linhas.mapped("quantidade")), len(marcas))

    def _sid(self):
        return [c.value for c in self.opener.cookies if c.name == "session_id"][-1]

    def test_sessao_trocada_ao_confirmar_o_codigo(self):
        """M2P-B1: o código confirmado troca o `session_id` (fixação de sessão); a confirmação
        continua valendo no navegador, com o cookie novo — e o antigo não a carrega."""
        r = self._rpc("/adesao/api/identificar", cpf=CPF_NOVO, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 99123-4567")["ok"])
        antes = self._sid()
        self.assertTrue(self._rpc("/adesao/api/codigo", codigo=self._codigo())["ok"])
        depois = self._sid()
        self.assertNotEqual(antes, depois)
        import odoo.http
        velha = odoo.http.root.session_store.get(antes)
        self.assertFalse((velha or {}).get("gz_adesao_aut"), "o sid antigo não leva a confirmação")
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR),
                                  documentos_depois=True)["ok"])
        r = self._rpc("/adesao/api/enviar", dependentes=[], revisar=True)
        if not r["revisar"]["assinar"]:
            self.skipTest("termo de adesão não configurado nesta base")
        self.assertTrue(r["revisar"]["sessao"], "a confirmação segue valendo com o cookie novo")
        # e de novo no código da assinatura (janela vencida)
        self._adesao().sudo().autenticado_em = fields.Datetime.now() - timedelta(minutes=31)
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo_enviar")["ok"])
        antes = self._sid()
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo", codigo=self._codigo())["sessao"])
        self.assertNotEqual(antes, self._sid())
        self.assertTrue(self._assinar()["ok"])

    def test_janela_vencida_pede_o_codigo_uma_vez(self):
        _r, adesao = self._ate_revisar()
        adesao.sudo().autenticado_em = fields.Datetime.now() - timedelta(minutes=31)
        self.assertFalse(self._rpc("/adesao/api/revisar")["sessao"])
        r = self._assinar()
        self.assertTrue(r.get("codigo"), r)
        self.assertEqual(r["final"], "4567")
        self.assertNotEqual(adesao.contrato_id.estado, "assinado")
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo_enviar")["ok"])
        self.assertEqual(len(self._codigos()), 2)
        self.assertFalse(self._rpc("/adesao/api/assinar_codigo", codigo="000000"
                                   if self._codigo() != "000000" else "111111")["ok"])
        v = self._rpc("/adesao/api/assinar_codigo", codigo=self._codigo())
        self.assertTrue(v["ok"] and v["sessao"], v)
        self.assertTrue(self._assinar()["ok"])
        adesao.invalidate_recordset()
        self.assertEqual(adesao.contrato_id.estado, "assinado")

    def test_outro_aparelho_pede_o_codigo(self):
        _r, adesao = self._ate_revisar()
        # o mesmo cookie em outro aparelho (navegador diferente): a confirmação não vale
        r = self._rpc_ua("/adesao/api/assinar_sessao", OUTRO_APARELHO, aceite=True)
        self.assertTrue(r.get("codigo"), r)
        self.assertNotEqual(adesao.contrato_id.estado, "assinado")
        # outro navegador, sem a sessão: nem a tela de assinar abre
        self.opener.cookies.clear()
        r = self._rpc("/adesao/api/revisar")
        self.assertFalse(r["ok"])
        self.assertEqual(self.url_open("/adesao/termo").status_code, 404)
        self.assertFalse(self._rpc("/adesao/api/assinar_sessao", aceite=True)["ok"])

    def test_link_do_whatsapp_pede_o_codigo_uma_vez(self):
        _r, adesao = self._ate_revisar()
        self.opener.cookies.clear()
        link = adesao._gz_link_acompanhar()
        self.url_open(link[link.index("/adesao/r/"):], headers={"User-Agent": "Mozilla/5.0 Chrome/126"})
        x = self._rpc("/adesao/api/pedido/assinar")
        self.assertTrue(x["ok"], x)
        self.assertTrue(x["revisar"]["assinar"])
        self.assertFalse(x["revisar"]["sessao"])
        self.assertTrue(self._assinar().get("codigo"))
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo_enviar")["ok"])
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo", codigo=self._codigo())["ok"])
        self.assertTrue(self._assinar()["ok"])
        self.assertEqual(adesao.contrato_id.estado, "assinado")

    def test_levo_na_recepcao_para_os_lembretes_e_a_equipe_captura(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        r = self._rpc("/adesao/api/fotos_escolha", escolha="recepcao")
        self.assertTrue(r["ok"], r)
        adesao.invalidate_recordset()
        self.assertEqual(adesao.docs_escolha, "recepcao")
        self.assertIn("Vai levar os documentos na recepção", adesao.alertas)
        self.assertEqual(adesao._gz_parado_situacao(), "documentos_na_recepcao")
        self.assertEqual(adesao._gz_parado_momento(), "documentos_faltam")
        # os lembretes de documentos não saem
        agora = fields.Datetime.now()
        self.assertFalse(adesao._gz_lembrar("documentos_faltam", agora + timedelta(days=10)))
        self.assertFalse(adesao.envio_ids.filtered(lambda e: e.momento == "documentos_faltam"))
        # a tela das fotos não volta a abrir neste navegador
        self.assertNotIn("fotos", self._rpc("/adesao/api/opcoes"))
        # a recepção captura no balcão: o pedido fica completo
        adesao.sudo().write({"tipo_documento": "cnh"})
        for campo in ("foto_conta", "foto_documento"):
            adesao.sudo().write({campo: _foto().split(",")[1]})
            adesao.sudo()._gz_pendencias_depois_da_captura(campo)
        self.assertEqual(adesao._gz_fotos_faltando(), [])
        self.assertIn("documentos", adesao.funil_marcas)

    def test_enviar_depois_manda_o_link_na_hora_e_nao_promete_horario(self):
        """Prévia funcional: [Enviar depois] manda o link das fotos NA HORA (os lembretes seguem
        depois) e a tela diz até quando vale; sem os documentos, a tela não promete o horário da
        conferência ("A conferência começa assim que recebermos as 2 fotos")."""
        self.unidade.write({"gz_adesao_docs_lembrete_horas": 24, "gz_adesao_docs_lembretes_max": 3})
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        r = self._rpc("/adesao/api/fotos_escolha", escolha="depois")
        self.assertTrue(r["ok"], r)
        self.assertRegex(r["aviso"], r"^Enviamos agora no seu WhatsApp o link para as fotos — vale "
                                     r"até \d{2}/\d{2}\.$")
        self._rodar_fila()
        links = self._textos("/adesao/documentos/%s/" % adesao.id)
        self.assertEqual(len(links), 1, "o link das fotos saiu na hora")
        self.assertIn("a foto da conta de luz e a foto do documento", links[0])
        self.assertEqual(adesao.docs_escolha, "depois")
        # os lembretes seguem depois: nada novo antes das 24 h deste envio
        self.assertFalse(adesao._gz_lembrar("documentos_faltam", fields.Datetime.now()
                                            + timedelta(hours=2)))
        tela = r["tela"]
        conferencia = [p for p in tela["passos"] if "onferência" in p["rotulo"]]
        self.assertEqual(conferencia[0]["rotulo"], "A conferência começa assim que recebermos as 2 fotos")
        self.assertIn("assim que recebermos as 2 fotos", tela["texto"])
        self.assertNotRegex(tela["texto"], r"(hoje|amanhã) até")
        # com as fotos, o horário volta
        adesao.sudo().write({"tipo_documento": "cnh", "foto_conta": _foto().split(",")[1],
                             "foto_documento": _foto().split(",")[1]})
        tela = adesao._gz_tela_final()
        self.assertNotIn("assim que recebermos", tela["texto"])

    def test_volta_pelo_site_assina_com_um_codigo(self):
        """Prévia funcional: quem não assinou e volta pelo site (convênio + CPF) num navegador novo
        vê "Assinar agora": o código no celular do pedido, uma vez, e direto ao "Revise e assine"."""
        _r, adesao = self._ate_revisar(dependentes=[])
        self.opener.cookies.clear()
        r = self._rpc("/adesao/api/identificar", cpf=CPF_NOVO, convenio_id=self.coop.id)
        self.assertTrue(r["ok"] and r["em_curso"], r)
        self.assertTrue(r["pedido"]["assinar"], "o botão 'Assinar agora' aparece")
        js = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "src", "js",
                               "gz_adesao.js"), encoding="utf-8").read()
        self.assertIn("telaCodigoPedido(x.final, Object.assign({}, op, {assinar: true, envio: x}))", js)
        antes = len(self._codigos())
        self.assertTrue(self._rpc("/adesao/api/pedido/codigo_enviar")["ok"])
        self.assertTrue(self._rpc("/adesao/api/pedido/codigo", codigo=self._codigo())["ok"])
        x = self._rpc("/adesao/api/pedido/assinar")
        self.assertTrue(x["revisar"]["assinar"] and x["revisar"]["sessao"], x)
        self.assertTrue(self._assinar()["ok"])
        self.assertEqual(len(self._codigos()) - antes, 1, "um código só na volta")
        self.assertEqual(adesao.contrato_id.estado, "assinado")

    def test_inclusao_curta_sem_fotos(self):
        r = self._rpc("/adesao/api/identificar", cpf=self.titular.vat, convenio_id=self.coop.id,
                      desde_t1=12)
        self.assertTrue(r["ok"] and r["encontrado"], r)
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com")["ok"])
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"] and not info.get("cadastro"), info)
        r = self._rpc("/adesao/api/enviar", dependentes=[DEP], revisar=True)
        self.assertTrue(r["ok"], r)
        adesao = self.env["gz.clinica.adesao"].sudo().search(
            [("titular_id", "=", self.titular.id)], order="id desc", limit=1)
        if not r["revisar"]["assinar"]:
            self.skipTest("termo de inclusão não configurado nesta base")
        self.assertIn("aumenta R$ 18", r["revisar"]["linhas"][0])
        a = self._assinar()
        self.assertTrue(a["ok"], a)
        self.assertFalse(a["fotos"], "inclusão não pede fotos do titular")
        self.assertEqual(len(self._codigos()), 1)
        marcas = adesao.funil_marcas
        self.assertLessEqual(fields.Datetime.to_datetime(marcas["t1"]),
                             fields.Datetime.to_datetime(marcas["t2"]) - timedelta(seconds=11))

    def test_api_do_gz_sign_nao_aceita_outro_pedido_nem_rpc(self):
        _r, adesao = self._ate_revisar()
        # a identidade que o gz_sign confere vem do pedido
        self.assertEqual(adesao._gz_sign_identidade_autenticada()["cpf"], "39053344705")
        # o segredo da sessão nunca vai para a trilha
        segredo = [v for k, v in self._sessao_do_opener().get("gz_adesao_aut", {}).items() if k == "s"]
        evidencia = adesao._gz_evidencia_da_sessao(segredo[0] if segredo else "x", "1.2.3.4", "ua")
        self.assertNotIn(segredo[0] if segredo else "x", evidencia["sessao_ref"])
        # por RPC, o método do pedido é privado
        self.authenticate("admin", "admin")
        resposta = self.url_open("/web/dataset/call_kw", data=json.dumps({
            "jsonrpc": "2.0", "method": "call", "params": {
                "model": "gz.clinica.adesao", "method": "_gz_assinar_com_sessao",
                "args": [[adesao.id], "x", "1", "ua"], "kwargs": {}}}),
            headers={"Content-Type": "application/json"}).json()
        self.assertIn("error", resposta)
        self.assertNotEqual(adesao.contrato_id.estado, "assinado")

    def _sessao_do_opener(self):
        import odoo.http
        sid = [c.value for c in self.opener.cookies if c.name == "session_id"][-1]
        sessao = odoo.http.root.session_store.get(sid)
        return {chave: sessao[chave] for chave in sessao if chave.startswith("gz_adesao")}

    def test_selfie_ligada_vai_para_a_tela_das_fotos(self):
        self.unidade.gz_adesao_pedir_selfie = True
        _r, adesao = self._ate_revisar(dependentes=[])
        r = self._assinar()
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["fotos"]["selfie"])
        self.assertIn("foto_selfie", r["fotos"]["faltam"])


class _M2Tour(_M2):
    """O fluxo inteiro no navegador, com a câmera simulada do gz_clinica e o código fixado.

    FN1 (2110b): o convênio ganha um nome público que JÁ começa com "Convênio" (`nome_convenio`,
    com e sem acento/maiúsculas): a página não pode escrever "Convênio Convênio …"; o tour
    preenche o e-mail e o CPF do dependente, e confere o alerta e a falta do "Prefiro fazer com
    ajuda" depois de assinado."""

    nome_convenio = "Convênio Coop Auto"

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.coop.gz_adesao_nome = self.nome_convenio
        # o filestore do modelo (`clin_w*`) sem alguns bundles: como na FK2, compila de novo
        anexos = self.env["ir.attachment"].sudo().search(
            ["|", ("url", "=like", "/web/assets/%"), "&", ("res_field", "!=", False),
             ("res_model", "in", ["website", "res.company", "res.partner"])])
        anexos.filtered(lambda a: a.store_fname
                        and not os.path.exists(a._full_path(a.store_fname))).unlink()
        fixo = patch("odoo.addons.gz_clinica_adesao.models.adesao.secrets.randbelow",
                     return_value=123456)
        fixo.start()
        self.addCleanup(fixo.stop)

    def _fluxo(self):
        with mute_logger(*SILENCIO):
            self.start_tour("/adesao", "gz_adesao_fluxo_curto", timeout=300)
        adesao = self._adesao()
        self.assertEqual(adesao.tipo, "cadastro")
        self.assertEqual(adesao.estado, "pendente")
        self.assertEqual(adesao.contrato_id.estado, "assinado")
        self.assertEqual(len(self._codigos()), 1)
        self.assertEqual(adesao.t_cidade, "Morro da Fumaça")
        self.assertEqual(adesao.tipo_documento, "cnh")
        self.assertTrue(adesao.foto_conta and adesao.foto_documento)
        self.assertFalse(adesao.foto_selfie)
        self.assertEqual(adesao._gz_fotos_faltando(), [])
        self.assertEqual(adesao.dependente_ids.mapped("nome"), ["Lia Pereira Dias"])
        # FN1: o e-mail do titular e o CPF do dependente chegaram
        self.assertEqual(adesao.t_email, "carlos.dias@example.com")
        # FW2: o e-mail veio da T2 (celular e e-mail) e o código saiu pelos dois canais
        self.assertEqual(adesao.codigo_situacao, "ambos")
        self.assertEqual(adesao.sudo().email_codigo, "carlos.dias@example.com")
        self.assertEqual(adesao.dependente_ids.cpf, "13797262043")
        for etapa in ("t1", "t2", "codigo", "t3", "t4", "t5", "assinado", "t6", "documentos"):
            with self.subTest(etapa=etapa):
                self.assertIn(etapa, adesao.funil_marcas)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fm2", "gz_up_fn1", "gz_up_fw2")
class TestM2TourCelular(_M2Tour, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_fluxo_curto_no_celular(self):
        self._fluxo()


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fm2", "gz_up_fn1", "gz_up_fw2")
class TestM2TourComputador(_M2Tour, HttpCase):
    browser_size = "1280x800"
    nome_convenio = "CONVENIO Coop Auto"          # FN1: sem acento e em maiúsculas

    @odoo.tests.no_retry
    def test_fluxo_curto_no_computador(self):
        self._fluxo()
