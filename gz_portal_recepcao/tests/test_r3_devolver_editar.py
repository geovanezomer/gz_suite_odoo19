# -*- coding: utf-8 -*-
"""R3 — Devolver ao associado (ele corrige pelo celular e assina de novo, com a mesma regra de
vigência) e Editar contrato (F15/D-R4: aditivo de dados do titular ativo, que vale ao ser assinado;
só dependentes novos = a inclusão de sempre), com os termos REAIS e a PESSOA assinando no celular
dela.

Vermelhos: todos (na `r2` as rotas, os campos, o tipo de termo e o efeito não existem)."""
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

# `campos` aqui é o `odoo.fields` de um teste (apelido antigo): o ajudante entra com outro nome
from .comum import AREA, ATO, CSRF, FORM_CONFIRMAR, formulario
from .comum import campos as campos_do_form
from .comum_r3 import CPF, _R3


def _linhas_do_site(pedido):
    return [{"id": l.id, "nome": l.nome, "data_nascimento": str(l.data_nascimento or ""),
             "cpf": l.cpf or "", "sexo": l.sexo or "", "parentesco": l.parentesco,
             "nome_mae": l.nome_mae or "", "nome_pai": l.nome_pai or ""}
            for l in pedido.dependente_ids.filtered(lambda l: l.situacao in ("novo", "aguardando",
                                                                              "conferencia"))]


@tagged("post_install", "-at_install", "gz_up_fr3", "gz_portal_recepcao")
class TestR3Devolver(_R3, HttpCase):

    def _devolver(self, pedido, motivo):
        caminho = AREA + "/pedido/%d/devolver" % pedido.id
        html, csrf, ato, versao = self._form(caminho)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(caminho, data={"csrf_token": csrf, "ato": ato,
                                                    "versao": versao, "motivo": motivo},
                                     allow_redirects=False)
        pedido.invalidate_recordset()
        return html, resposta

    def test_devolver_de_ponta_a_ponta(self):
        pedido = self._cadastro_assinado()
        antigo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        html, resposta = self._devolver(pedido, "curto")
        for esperado in ("Devolver para o associado corrigir", "O que ele precisa corrigir?",
                         "O termo assinado continua valendo até ele assinar o novo",
                         "Enviar link ao associado", "[o que você escrever]"):
            self.assertIn(esperado, html)
        self.assertIn("pelo menos 10 letras", resposta.text)
        self.assertFalse(pedido.gz_rc_devolvido_em)
        _h, resposta = self._devolver(pedido, "o número da casa está faltando")
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        self.assertIn("aviso=devolvido", resposta.headers["Location"])
        self.assertTrue(pedido.gz_rc_devolvido_em)
        self.assertEqual(pedido.gz_rc_devolvido_por_id, self.recep)
        self.assertNotIn("Carlos", self.url_open(AREA + "?aba=conferir").text, "saiu de Para conferir")
        lista = self.url_open(AREA + "?aba=esperando&filtro=reassinatura").text
        self.assertIn("Devolvido para corrigir e assinar de novo", lista)
        self.assertEqual(antigo.gz_rc_vigencia, False, "devolver não mexe no termo")
        # a mensagem com o que corrigir e o link
        mensagem = self._como_pessoa(trecho="pediu uma correção")
        self.assertIn("o número da casa está faltando", mensagem)
        situacao = pedido._gz_situacao_publica(detalhe=True)
        self.assertEqual(situacao["titulo"], "A recepção pediu uma correção")
        self.assertTrue(situacao["alterar"])
        # a PESSOA corrige pelo link (código no celular do pedido) e assina de novo
        self.assertTrue(self._rpc("/adesao/api/pedido/codigo_enviar")["ok"])
        info = self._rpc("/adesao/api/pedido/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        titular = dict(info["salvos"]["dados"], numero="121")
        r = self._rpc("/adesao/api/pedido/salvar", aceite=True, titular=titular,
                      dependentes=_linhas_do_site(pedido))
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["mudou"])
        pedido.invalidate_recordset()
        antigo.invalidate_recordset()
        self.assertFalse(pedido.gz_rc_devolvido_em, "corrigido: deixa de estar devolvido")
        self.assertEqual(antigo.gz_rc_vigencia, "em_substituicao", "a mesma regra de vigência")
        revisar = r["revisar"]
        self.assertIn("correções que você fez", revisar["mudou_texto"])
        self.assertNotIn("mudou_aviso", revisar, "a correção é dele: sem o \"Não pedi\"")
        mudou = {m["rotulo"]: (m["antes"], m["depois"]) for m in revisar["mudou"]}
        self.assertEqual(mudou["Número"], ("120", "121"))
        correcao = pedido.gz_rc_correcao_ids
        self.assertEqual(correcao.origem, "associado")
        self.assertEqual(correcao.motivo, "o número da casa está faltando")
        # assina com o código que acabou de confirmar (a correção é dele)
        assinou = self._assinar()
        self.assertTrue(assinou["ok"], assinou)
        antigo.invalidate_recordset()
        self.assertEqual(antigo.gz_rc_vigencia, "substituido")

    def test_ficha_celular_abre_o_whatsapp_sem_texto(self):
        """29/10/2026 (dono): na ficha de conferência, o celular confirmado abre o WhatsApp."""
        pedido = self._cadastro_assinado()
        html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertIn("data-gz-wa-ficha", html)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/whatsapp" % pedido.id, data={
                "csrf_token": CSRF.search(html).group(1), "sem_texto": "1"}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-600:])
        self.assertTrue(resposta.headers["Location"].startswith("https://wa.me/55"))
        self.assertNotIn("text=", resposta.headers["Location"])
        self.assertTrue(self.env["gz.recepcao.log"].sudo().search_count(
            [("pedido_id", "=", pedido.id), ("ato", "=", "whatsapp")]))

    def test_limite_de_codigos_a_devolucao_zera_e_a_recepcao_libera(self):
        """28/10/2026 (dono): devolver (e corrigir) pede código novo — não gasta o limite; e a
        ficha mostra o bloqueio com o botão "Liberar novo código" (registrado)."""
        from odoo import fields as campos
        pedido = self._cadastro_assinado()
        pedido.sudo().write({"edicao_envios": 6, "edicao_envios_desde": campos.Datetime.now()})
        self._devolver(pedido, "o número da casa está faltando")
        self.assertEqual(pedido.edicao_envios, 0, "a devolução libera os códigos")
        self.assertTrue(pedido.codigo_liberado_em)
        pedido.sudo().write({"edicao_envios": 6, "edicao_envios_desde": campos.Datetime.now()})
        html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertIn("O associado atingiu o limite de códigos", html)
        self.assertIn("/pedido/%d/liberar_codigo" % pedido.id, html)
        # o formulário de liberar, dentro do aviso do limite (`data-gz-codigo-bloqueado`)
        liberar = formulario(html, '//*[@data-gz-codigo-bloqueado]'
                                   '//form[contains(@action, "/liberar_codigo")]')
        self.assertIsNotNone(liberar, "o aviso do limite sem o formulário de liberar")
        token = CSRF.search(html).group(1)
        ato = campos_do_form(liberar)["ato"]
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/liberar_codigo" % pedido.id,
                                     data={"csrf_token": token, "ato": ato}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-600:])
        self.assertIn("aviso=codigo_liberado", resposta.headers["Location"])
        pedido.invalidate_recordset()
        self.assertEqual(pedido.edicao_envios, 0)
        self.assertTrue(self.env["gz.recepcao.log"].sudo().search_count(
            [("pedido_id", "=", pedido.id), ("ato", "=", "liberou_codigo")]))
        self.assertNotIn("O associado atingiu o limite de códigos",
                         self.url_open(AREA + "/pedido/%d" % pedido.id).text)

    def test_reenviar_o_link_do_devolvido(self):
        pedido = self._cadastro_assinado()
        self._devolver(pedido, "o número da casa está faltando")
        html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        # V5 (dono, 10/11): o motivo fica no Andamento (e no Histórico), sem a faixa que o repetia
        self.assertIn("Devolvido para corrigir: o número da casa está faltando", html)
        self.assertNotIn("Devolvido ao associado para corrigir", html)
        self.assertNotIn("Devolvido para corrigir e assinar de novo", html)
        token = CSRF.search(html).group(1)
        ato = ATO.search(html).group(1)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/reenviar" % pedido.id,
                                     data={"csrf_token": token, "ato": ato},
                                     allow_redirects=False)
        self.assertIn("aviso=reenviado", resposta.headers.get("Location", ""), resposta.text[-600:])
        self.assertEqual(len(pedido.envio_ids.filtered(lambda e: e.momento == "devolvido")), 2)


@tagged("post_install", "-at_install", "gz_up_fr3", "gz_portal_recepcao")
class TestR3Editar(_R3, HttpCase):

    def _contrato_aprovado(self):
        pedido = self._cadastro_assinado()
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""), resposta.text[-800:])
        return pedido

    def _editar(self, vinculo, confirmar=True, **mudar):
        caminho = AREA + "/editar/%d" % vinculo.id
        html, csrf, ato, versao = self._form(caminho)
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        dados = dict(form["titular"], sem_email="", csrf_token=csrf, ato=ato, versao=versao,
                     etapa="revisar")
        dados.pop("motivo_email", None)
        dados.update({k: v for k, v in mudar.items() if not k.startswith("ex_") and k != "novos"})
        deps = mudar.get("ex") or {}
        dados["ex_vid"] = [str(d["vid"]) for d in form["dependentes"]]
        for campo in ("nome", "data_nascimento", "cpf", "nome_mae", "nome_pai"):
            dados["ex_%s" % campo] = [deps.get(i, {}).get(campo, d[campo] or "")
                                      for i, d in enumerate(form["dependentes"])]
        for item in mudar.get("novos") or []:
            for campo, valor in item.items():
                dados.setdefault("dep_%s" % campo, []).append(valor)
        with mute_logger(*SILENCIO):
            revisao = self.url_open(caminho, data=dados)
        # o mesmo portão do `_editar` do `comum_r4`: só confirma a revisão que traz o que confirma
        form = formulario(revisao.text, FORM_CONFIRMAR) if confirmar else None
        if form is None:
            return html, revisao, None
        envio = dict(campos_do_form(form), etapa="confirmar")
        with mute_logger(*SILENCIO):
            confirmacao = self.url_open(caminho, data=envio, allow_redirects=False)
        return html, revisao, confirmacao

    def _pedido_do_vinculo(self, vinculo):
        return self.env["gz.clinica.adesao"].sudo().search(
            [("titular_vinculo_id", "=", vinculo.id), ("tipo", "=", "inclusao")],
            order="id desc", limit=1)

    def test_concluidos_mostra_cpf_uc_e_whatsapp_sem_texto(self):
        """27/10/2026 (dono): abaixo do nome, o CPF, a UC do titular e o celular; o celular abre
        o WhatsApp SEM o texto pronto (e o clique fica registrado)."""
        original = self._contrato_aprovado()
        dados = self.env["gz.recepcao.consulta"]._gz_linha_resolvidos(original, None, None)
        self.assertRegex(dados["cpf"], r"^\d{3}\.\d{3}\.\d{3}-\d{2}$", "CPF inteiro")
        self.assertTrue(dados["uc"])
        html = self.url_open(AREA + "?aba=resolvidos").text
        linha = html[html.index("gz-dados-titular"):][:3000]
        self.assertIn("CPF %s" % dados["cpf"], linha)
        self.assertIn("UC %s" % dados["uc"], linha)
        self.assertIn('name="sem_texto" value="1"', linha)
        self.assertIn("/pedido/%d/whatsapp" % original.id, linha)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/whatsapp" % original.id, data={
                "csrf_token": CSRF.search(html).group(1), "sem_texto": "1"},
                allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-600:])
        destino = resposta.headers["Location"]
        self.assertTrue(destino.startswith("https://wa.me/55"), destino)
        self.assertNotIn("text=", destino)

    def test_aditivo_de_ponta_a_ponta(self):
        original = self._contrato_aprovado()
        vinculo = original.titular_vinculo_id
        titular = vinculo.paciente_id
        lia = vinculo._gz_vinculos_familia(titular, vinculo.convenio_id).filtered(
            lambda v: v.paciente_id.name == "Lia Pereira Dias")
        evidencia = vinculo.aceite_evidencia
        multa = vinculo.gz_calcular_multa()
        # Resolvidos e a BUSCAR: o "Editar contrato" leva à ficha da família (OP, 25/11)
        self.assertIn("/recepcao/contratos/familia/%d" % vinculo.id,
                      self.url_open(AREA + "?aba=resolvidos").text)
        html, revisao, confirmacao = self._editar(
            vinculo, numero="121", ex={0: {"nome": "Lia Pereira Dias Souza"}})
        # OP (25/11): o formulário sem recorte se chama "Editar contrato" (o "Contrato de
        # dependentes" do menu é a busca de contratos)
        for esperado in ("Editar contrato", "Carlos Pereira Dias", "Não podem ser alterados aqui",
                         "Revisar e enviar para nova assinatura", "Incluir dependentes"):
            self.assertIn(esperado, html)
        self.assertNotIn('name="cpf"', html)
        self.assertNotIn('name="celular"', html)
        for esperado in ("Confira os dados antes de enviar", "O que muda (aditivo):",
                         "Rua das Flores, 120", "Rua das Flores, 121", "Lia Pereira Dias Souza",
                         "Isto gera um <b>aditivo</b>", "a permanência não muda",
                         "Enviar para o celular do titular", "O que vai acontecer"):
            self.assertIn(esperado, revisao.text)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        pedido = self._pedido_do_vinculo(vinculo)
        self.assertIn("/contrato/%d" % pedido.id, confirmacao.headers["Location"])
        self.assertTrue(pedido.gz_rc_aditivo)
        self.assertEqual(pedido.estado, "aguardando_assinatura")
        aditivo = pedido._gz_termo_para_assinar()
        self.assertEqual(aditivo.efeito, "aditivo")
        self.assertEqual(aditivo.gz_aditivo_original_id,
                         original._gz_termos().filtered(lambda t: t.estado == "assinado")[-1:])
        self.assertFalse(pedido.lead_id, "o aditivo não é venda: sem lead")
        # O3T3A (D2): o endereço muda na hora, sem termo; o nome da Lia espera a assinatura
        titular.invalidate_recordset()
        self.assertEqual(titular.street, "Rua das Flores, 121", "D2: o endereço vale na hora")
        self.assertEqual(lia.paciente_id.name, "Lia Pereira Dias", "o contrato atual vale até assinar")
        self.assertIn("Aditivo ao contrato", self.url_open(
            AREA + "?aba=esperando&filtro=reassinatura").text)
        # a PESSOA: a mensagem da correção, "Confira o que mudou", código e assina
        mensagem = self._como_pessoa(trecho="corrigiu o seu contrato")
        self.assertIn("Não pediu esta correção?", mensagem)
        revisar = self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertIn("revisou os dados do seu contrato (aditivo)", revisar["mudou_texto"])
        self.assertIn("a mensalidade, a permanência mínima e a multa não mudam",
                      " ".join(revisar["linhas"]))
        # assinado: os dados entram; plano, permanência, multa e aceite como estavam
        titular.invalidate_recordset()
        vinculo.invalidate_recordset()
        self.assertEqual(aditivo.estado, "assinado")
        self.assertEqual(aditivo.efeito_estado, "executado", aditivo.efeito_mensagem)
        self.assertEqual(titular.street, "Rua das Flores, 121")
        self.assertEqual(lia.paciente_id.name, "Lia Pereira Dias Souza")
        self.assertEqual(vinculo.aceite_evidencia, evidencia)
        self.assertEqual(vinculo.gz_calcular_multa(), multa)
        self.assertEqual(pedido.estado, "concluida", "o aditivo sozinho se encerra na assinatura")
        self._como(self.recep)
        self.assertIn("Aditivo assinado pelo titular", self.url_open(AREA + "?aba=resolvidos").text)

    def test_so_dependente_novo_e_a_inclusao_de_sempre(self):
        original = self._contrato_aprovado()
        vinculo = original.titular_vinculo_id
        _h, revisao, confirmacao = self._editar(vinculo, novos=[{
            "nome": "Bia Pereira Dias", "data_nascimento": "2019-02-02", "parentesco": "filho",
            "cpf": "", "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}])
        self.assertIn("Dependentes a incluir:", revisao.text)
        self.assertNotIn("O que muda (aditivo):", revisao.text)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        pedido = self._pedido_do_vinculo(vinculo)
        self.assertFalse(pedido.gz_rc_aditivo)
        termo = pedido._gz_termo_para_assinar()
        self.assertEqual(termo.tipo_id, self.env.ref("gz_contratos_clinica.tipo_termo_inclusao"))
        self.assertEqual(pedido.dependente_ids.mapped("nome"), ["Bia Pereira Dias"])

    def test_nada_mudou_e_pedido_aberto_recusam(self):
        original = self._contrato_aprovado()
        vinculo = original.titular_vinculo_id
        _h, revisao, _c = self._editar(vinculo)
        self.assertIn("Nada mudou", revisao.text)
        # O3T3A (D2): o número da casa não abre pedido; o nascimento abre (aditivo)
        _h, _r, confirmacao = self._editar(vinculo, nascimento="1985-04-13")
        self.assertEqual(confirmacao.status_code, 303)
        _h, _r, segunda = self._editar(vinculo, nascimento="1985-04-14")
        self.assertIn("Já existe um pedido em andamento", segunda.text)

    def test_so_o_contrato_da_unidade_e_assinado_no_sistema_novo(self):
        original = self._contrato_aprovado()
        vinculo = original.titular_vinculo_id
        self.assertEqual(self.url_open(AREA + "/editar/%d" % (vinculo.id + 100000)).status_code,
                         404)
        # o titular do cenário (sem contrato assinado no sistema novo): 404
        self.assertEqual(self.url_open(AREA + "/editar/%d" % self.vinculo.id).status_code, 404)
        busca_html = self.url_open(AREA).text
        resposta = self.url_open(AREA + "/buscar", data={"csrf_token": CSRF.search(busca_html).group(1),
                                                         "q": CPF})
        # OP (25/11): o "Editar contrato" da busca leva à ficha da família
        self.assertIn("/recepcao/contratos/familia/%d" % vinculo.id, resposta.text)
        outra = self.env["res.company"].create({"name": "Outra unidade (editar)",
                                                "gz_rc_ligada": True})
        vinculo.convenio_id.sudo().convenio_company_id = outra
        self.assertEqual(self.url_open(AREA + "/editar/%d" % vinculo.id).status_code, 404)
