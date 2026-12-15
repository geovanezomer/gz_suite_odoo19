# -*- coding: utf-8 -*-
"""Correção 1 da obra 0512 (revisão independente de 05/12/2026), balcão.

* Q54: a saída a pedido do PRÓPRIO dependente tem texto de uma linha em nome dele; o termo do
  titular não muda. Vermelho no HEAD: o termo dizia "{titular} … registra a saída".
* Q55: o titular é avisado também por WhatsApp (momento `saida_pelo_proprio` da fila única), sem
  dado sensível. Vermelho no HEAD: o momento não existia.
* Q56: "Virar titular" — a saída é assinada pelo DEPENDENTE (o mesmo caminho do "Sair do
  convênio"), e o titular é avisado. Vermelho no HEAD: o contratante era o titular.
* Q53: "Mudar de titular" — o termo da família nova nasce SEMPRE (mesmo com o envio automático de
  inclusão desligado), e a mudança vale na hora. Vermelho no HEAD: sem o envio automático, nenhum
  termo nascia.
* REV-2/Q50: o "Incluir dependente" do balcão (a prévia do Editar contrato) aponta o "Desfazer a
  saída" do gestor quando quem volta saiu desta família e o desfazer é possível — a frase é a do
  NÚCLEO (`_gz_frases_desfazer_saida` → `_gz_frase_desfazer_saida`, a mesma do "Incluir de novo"
  do backend), com o link do registro para o gestor no motivo "Saída por engano". Vermelho no
  HEAD 11d2e42: a prévia do balcão não falava do "Desfazer a saída" (a chave `desfazer_saida`
  não existia e a página não tinha o aviso).

Rodar: --test-tags gz_0512_corr1
"""
import re

from odoo.tests import HttpCase, tagged

from .comum import AREA, arvore
from .comum_r3 import DAVI_CPF
from .test_0512_integ import _Integ, _texto_pdf
from .test_o4a_porta import BRUNO_CPF, _erros, _texto

DAVI = {"nome": "Davi Pereira Dias", "data_nascimento": "1999-03-02", "parentesco": "filho",
        "cpf": DAVI_CPF, "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}


@tagged("post_install", "-at_install", "gz_0512_corr1", "gz_portal_recepcao")
class TestQ50IncluirDependenteNoBalcao(_Integ, HttpCase):

    def _tirar_davi(self):
        self.davi.sudo().gz_sair_pelo_proprio("teste da correção 1")
        self.davi.invalidate_recordset()
        self.assertFalse(self.davi.ativo)
        self.assertTrue(self.davi.sudo()._gz_saida_desfazivel(), "cenário: o desfazer é possível")

    def _previa(self, novos):
        Editar = self.env["gz.recepcao.editar"].with_user(self.recep)
        form = Editar._gz_form(self.vinculo)
        titular = {c: str(v or "") for c, v in form["titular"].items()}
        existentes = [dict({c: str(d.get(c) or "") for c in (
            "nome", "data_nascimento", "cpf", "nome_mae", "nome_pai", "sai")}, vid=str(d["vid"]))
            for d in form["dependentes"]]
        return Editar._gz_previa(self.vinculo, self.unidade, titular, existentes, novos, None)

    def test_incluir_quem_saiu_aponta_desfazer_a_saida(self):
        self._tirar_davi()
        previa = self._previa([dict(DAVI)])
        self.assertFalse(previa["erro"], previa["erro"])
        esperado = self.davi.sudo()._gz_frase_desfazer_saida()
        self.assertEqual(previa.get("desfazer_saida"), [esperado], "a frase é a do núcleo")
        self.assertIn("Desfazer a saída", esperado)
        # a página da revisão mostra o aviso e o caminho do registro "Saída por engano"
        _html, revisao, _conf = self._editar(self.vinculo, confirmar=False, novos=[dict(DAVI)])
        aviso = arvore(revisao.text).xpath('//*[@data-gz-desfazer-saida]')
        self.assertTrue(aviso, revisao.text[-1500:])
        self.assertIn("Desfazer a saída", aviso[0].text_content())
        self.assertEqual(aviso[0].xpath(".//a/@href"), [
            "/recepcao/contratos/familia/%d/gestor?motivo=saida_engano" % self.vinculo.id])

    def test_pessoa_nova_nao_ganha_o_aviso(self):
        """Guarda: quem nunca saiu desta família entra sem o aviso."""
        previa = self._previa([{"nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02",
                                "parentesco": "filho", "cpf": "", "nome_mae": "Rosa Pereira Dias",
                                "nome_pai": "Não declarado"}])
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertNotIn("desfazer_saida", previa)


@tagged("post_install", "-at_install", "gz_0512_corr1", "gz_portal_recepcao")
class TestSaidaAssinadaPeloDependente(_Integ, HttpCase):

    def _virar(self, vinculo):
        caminho = AREA + "/familia/%d/virar_titular/%d" % (self.vinculo.id, vinculo.id)
        resposta = self._postar(caminho, {"conferiu": "1"})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        return self.env["gz.contrato"].sudo().browse(numero)

    def _contratante(self, termo):
        return termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id

    def _envios(self):
        return self.env["gz.clinica.adesao.envio"].sudo().search([
            ("momento", "=", "saida_pelo_proprio"), ("partner_id", "=", self.vinculo.paciente_id.id)])

    # ── Q54 ─────────────────────────────────────────────────────────────
    def test_q54_texto_de_uma_linha_em_nome_do_dependente(self):
        termo = self._gerar(self.davi)
        proprio = self.env.ref("gz_contratos_clinica.versao_termo_exclusao_pelo_proprio")
        self.assertEqual(termo.versao_id, proprio)
        corpo = " ".join(str(termo.corpo_renderizado or "").split())
        self.assertIn("Eu, Davi Pereira Dias", corpo)
        self.assertIn("peço a minha saída do convênio, do grupo familiar de Carlos Pereira Dias",
                      corpo)
        self.assertNotIn("registra a saída", corpo)
        # uma fonte só (ajuste 2 da correção 1): a folha impressa junto com o termo diz QUEM
        # assina, sem repetir o pedido — o texto é o do modelo
        folha = _texto_pdf(self.env["gz.recepcao.saida"].sudo()._gz_folha(self.unidade, termo))
        self.assertIn("Dependente que pede a própria saída: Davi Pereira Dias", folha)
        self.assertNotIn("peço a minha saída", folha)

    def test_q54_o_termo_do_titular_nao_muda(self):
        """Guarda: a exclusão assinada pelo TITULAR fica com o texto de sempre."""
        Saida = self.env["gz.recepcao.saida"].sudo()
        achado = dict(Saida._gz_dados_titular(self.unidade, "exclusao", self.vinculo.sudo()),
                      tipo="exclusao")
        termo = Saida._gz_criar_do_titular(self.unidade, achado, "teste", [self.lia.id])
        self.assertEqual(self._contratante(termo), self.vinculo.paciente_id)
        self.assertEqual(termo.versao_id.modelo_id,
                         self.env.ref("gz_contratos_clinica.modelo_termo_exclusao"))

    # ── Q55 ─────────────────────────────────────────────────────────────
    def test_q55_titular_avisado_por_whatsapp_sem_dado_sensivel(self):
        self.assertFalse(self._envios())
        termo = self._gerar(self.davi)
        anexou = self._anexar(termo)
        self.assertEqual(anexou.status_code, 303, anexou.text[-800:])
        self.davi.invalidate_recordset()
        self.assertFalse(self.davi.ativo)
        envio = self._envios()
        self.assertEqual(len(envio), 1, "uma mensagem, pela fila única")
        self.assertEqual(envio.chave, "saida_pelo_proprio:%s@%s" % (
            self.davi.id, self.vinculo.paciente_id.id))
        texto = self.env["gz.clinica.adesao"].sudo()._gz_mensagem_texto_pessoa(
            "saida_pelo_proprio", self.vinculo.paciente_id, self.unidade, envio.contexto)
        self.assertIn("Davi saiu do seu grupo familiar", texto)
        for sensivel in (DAVI_CPF, "".join(c for c in DAVI_CPF if c.isdigit()), "Pereira Dias"):
            self.assertNotIn(sensivel, texto)
        # a mesma saída não manda duas
        self.davi.sudo()._gz_avisar_titular_da_saida()
        self.assertEqual(len(self._envios()), 1)

    # ── Q56 ─────────────────────────────────────────────────────────────
    def test_q56_virar_titular_assinado_pelo_dependente(self):
        janela = _texto(self._abrir(AREA + "/familia/%d/virar_titular/%d" % (
            self.vinculo.id, self.davi.id)))
        self.assertIn("quem assina o termo de saída é Davi", janela)
        self.assertIn("Carlos Pereira Dias é avisado", janela)
        termo = self._virar(self.davi)
        self.assertTrue(termo.gz_rc_para_ser_titular)
        self.assertFalse(termo.gz_rc_pelo_proprio)
        self.assertEqual(self._contratante(termo), self.davi.paciente_id, "quem assina é ele")
        self.assertEqual(termo.versao_id, self.env.ref(
            "gz_contratos_clinica.versao_termo_exclusao_pelo_proprio"))
        folha = _texto_pdf(self.env["gz.recepcao.saida"].sudo()._gz_folha(self.unidade, termo))
        self.assertIn("Dependente que pede a própria saída: Davi Pereira Dias", folha)
        self.assertNotIn("peço a minha saída", folha, "a declaração mora só no texto do termo")
        self.assertIn("peço a minha saída do convênio, do grupo familiar de Carlos Pereira Dias",
                      " ".join(str(termo.corpo_renderizado or "").split()))
        anexou = self._anexar(termo)
        self.assertEqual(anexou.status_code, 303, anexou.text[-800:])
        self.davi.invalidate_recordset()
        self.assertFalse(self.davi.ativo)
        saida = self.davi.sudo().evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertTrue(saida.gz_sem_troca)
        self.assertIn("para ter o próprio contrato", saida.motivo)
        aviso = self.vinculo.paciente_id.sudo().message_ids.filtered(
            lambda m: "para ter o próprio contrato" in (m.body or "")
            and self.vinculo.paciente_id in m.partner_ids)
        self.assertTrue(aviso, "o titular é avisado")
        self.assertEqual(len(self._envios()), 1, "e também pelo WhatsApp (Q55)")

    def test_q56_crianca_nao_vira_titular_nem_pelo_nucleo(self):
        self._fazer_menor(self.davi)
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            self.davi.sudo().gz_sair_para_ser_titular()
        self.assertTrue(self.davi.ativo)

    # ── Q53 ─────────────────────────────────────────────────────────────
    def test_q53_mudar_de_titular_termo_sempre_com_envio_desligado(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_termos.inclusao_auto", "False")
        self.assertFalse(self.lia.sudo()._gz_termo_automatico("inclusao"), "premissa")
        bruno = self.env["res.partner"].sudo().create({
            "name": "Bruno Novo Titular", "is_paciente": True, "vat": BRUNO_CPF,
            "phone": "48999660001", "data_nascimento": "1980-01-01"})
        novo = self.env["gz.clinica.paciente.convenio"].sudo().create({
            "paciente_id": bruno.id, "convenio_id": self.coop.id,
            "numero_identificacao": "55554444"})
        self.env["gz.contrato"].sudo()._cron_gz_termos_enviar()
        caminho = AREA + "/familia/%d/mudar_titular/%d" % (self.vinculo.id, self.lia.id)
        previa = _texto(self._postar(caminho, {"cpf": BRUNO_CPF, "etapa": "previa"}).text)
        self.assertIn("Bruno Novo Titular assina o termo de inclusão", previa)
        resposta = self._postar(caminho, {"cpf": BRUNO_CPF, "etapa": "confirmar",
                                          "presente": "1"})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        entra = self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", self.lia.paciente_id.id), ("titular_id", "=", bruno.id)])
        self.assertTrue(entra.ativo, "a mudança vale na hora")
        termo = self.env["gz.contrato"].sudo().search([
            ("dependente_vinculo_ids", "in", entra.ids), ("efeito", "in", ("inclusao", "adesao"))])
        self.assertEqual(len(termo), 1, "o termo da família nova nasce sempre")
        self.assertEqual(termo.vinculo_id, novo)
        self.assertEqual(self._contratante(termo), bruno, "quem assina é o novo titular")
        self.assertIn("feito=mudou_titular_termo", resposta.headers["Location"])


@tagged("post_install", "-at_install", "gz_0512_corr1", "gz_portal_recepcao")
class TestDivergenciaDaRemessaNoBalcao(_Integ, HttpCase):
    """REV-1 (ajuste 2 da correção 1): a recepcionista do balcão (usuária portal) vê, no "O que
    fazer agora" do Meu dia, as divergências ABERTAS da unidade dela ("a cooperativa cancelou e
    ainda está ativo"), com o link da família e o "Marcar resolvida" — a mesma gravação do backend
    (`_gz_marcar_resolvida`). A de outra unidade não aparece e a rota dela é o 404 neutro.
    Vermelho no HEAD af6a33a: nada da remessa chegava ao balcão (nem item, nem rota)."""

    def _linha(self, coop, vinculo, competencia):
        remessa = self.env["gz.clinica.convenio.remessa"].sudo().create(
            {"cooperativa_id": coop.id, "competencia": competencia})
        linha = self.env["gz.clinica.convenio.remessa.linha"].sudo().create({
            "remessa_id": remessa.id, "uc": vinculo.numero_identificacao,
            "cpf": "".join(c for c in vinculo.paciente_id.vat or "" if c.isdigit()),
            "nome": "Nome da cooperativa", "situacao": "cancelado",
            "competencia": self.unidade._gz_hoje().strftime("%Y-%m")})
        remessa.action_gz_conciliar()
        self.assertEqual(linha.divergencia, "cancelado_ativo")
        return linha

    def _outra_unidade(self):
        unidade_b = self.env["res.company"].sudo().create({"name": "Unidade B (corr1 balcão)"})
        coop_b = self.env["res.partner"].sudo().create({
            "name": "Cooperativa B (corr1)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": unidade_b.id})
        titular_b = self.env["res.partner"].sudo().create({
            "name": "Titular B Corr1", "is_paciente": True, "vat": _cpf_b(),
            "data_nascimento": "1980-01-01"})
        vinculo_b = self.env["gz.clinica.paciente.convenio"].sudo().create({
            "paciente_id": titular_b.id, "convenio_id": coop_b.id,
            "numero_identificacao": "88887777"})
        return unidade_b, coop_b, vinculo_b

    def _item(self, linha):
        # o servidor monta o Meu dia da UNIDADE da recepcionista (a porta passa a unidade)
        itens, _mais = self.env["gz.recepcao.consulta"]._gz_o_que_fazer_ordenado(self.unidade)
        return [i for i in itens if (i.get("form") or {}).get("action") ==
                AREA + "/remessa/%d/resolvida" % linha.id]

    def test_divergencia_da_unidade_no_meu_dia_e_resolvida_pelo_balcao(self):
        linha = self._linha(self.coop, self.vinculo, "2099-01")
        unidade_b, coop_b, vinculo_b = self._outra_unidade()
        linha_b = self._linha(coop_b, vinculo_b, "2099-02")
        self.assertNotIn(self.unidade, linha_b.unidade_ids, "premissa: a de B é só de B")
        # o "O que fazer agora" da unidade A: a sua, com o link da família; a de B, não
        [item] = self._item(linha)
        self.assertEqual(item["url"], AREA + "/familia/%d" % self.vinculo.id)
        self.assertFalse(self._item(linha_b))
        html = self._abrir(AREA)
        forms = arvore(html).xpath('//form[@action="%s/remessa/%d/resolvida"]' % (AREA, linha.id))
        self.assertTrue(forms, "o Meu dia mostra o Marcar resolvida")
        self.assertIn("Marcar resolvida", forms[0].text_content())
        self.assertFalse(arvore(html).xpath('//form[@action="%s/remessa/%d/resolvida"]' % (
            AREA, linha_b.id)))
        csrf = arvore(html).xpath('//input[@name="csrf_token"]/@value')[0]
        ato = forms[0].xpath('.//input[@name="ato"]/@value')[0]
        # a rota da linha de B (forjada pela recepção de A): o 404 neutro, nada muda
        forjada = self.url_open(AREA + "/remessa/%d/resolvida" % linha_b.id,
                                data={"csrf_token": csrf, "ato": ato}, allow_redirects=False)
        self.assertEqual(forjada.status_code, 404)
        self.assertFalse(linha_b.resolvida)
        # a da unidade: resolvida pela gravação do núcleo (a tarefa do backend também fecha)
        resposta = self.url_open(AREA + "/remessa/%d/resolvida" % linha.id,
                                 data={"csrf_token": csrf, "ato": ato}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        linha.invalidate_recordset()
        self.assertTrue(linha.resolvida)
        self.assertFalse(linha._gz_divergencia_tarefas())
        self.assertFalse(self._item(linha), "resolvida, sai do Meu dia")
        self.assertTrue(self.env["gz.recepcao.log"].sudo().search_count(
            [("ato", "=", "resolveu_divergencia")]))
        self.assertTrue(self.vinculo.ativo, "ninguém é desativado")


def _cpf_b():
    from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
    return _cpf("731488092")


@tagged("post_install", "-at_install", "gz_0512_corr1", "gz_portal_recepcao")
class TestSaidaDoBackendPeloTermo(_Integ, HttpCase):
    """Q57 (correção 1 da obra 0512, D1/CAN-1): o "Tirar do contrato" do backend gera o MESMO termo
    de exclusão do balcão; o dependente só sai quando o titular assina (o papel anexado). Q60: a
    recusa da saída barrada é a mesma no balcão. Vermelho no código antigo: o backend tirava na hora,
    sem termo; o balcão tinha frases próprias."""

    def test_q57_backend_gera_o_termo_e_so_sai_na_assinatura(self):
        from odoo.tests import new_test_user
        recep = new_test_user(self.env, login="corr1_recep_interna", company_id=self.unidade.id,
                              company_ids=[(6, 0, self.unidade.ids)],
                              groups="base.group_user,gz_clinica.group_recepcao")
        previa = self.davi.with_user(recep).gz_previa_confirmacao("saida")
        self.assertIn("só sai do contrato quando o termo estiver assinado", previa["linhas"][0])
        termo = self.davi.with_user(recep).gz_tirar_dependente("pedido do titular no balcão")
        self.davi.invalidate_recordset()
        self.assertTrue(self.davi.ativo, "nada muda antes da assinatura")
        termo = self.env["gz.contrato"].sudo().browse(termo.id)
        self.assertEqual(termo.gz_rc_saida, "exclusao", "o termo do balcão (FR14)")
        self.assertEqual(termo.dependente_vinculo_ids, self.davi)
        self.assertEqual(termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id,
                         self.vinculo.paciente_id, "quem assina é o titular")
        anexou = self._anexar(termo)
        self.assertEqual(anexou.status_code, 303, anexou.text[-800:])
        self.davi.invalidate_recordset()
        self.assertFalse(self.davi.ativo, "sai na assinatura")
        self.assertEqual(len(self.davi.sudo().evento_ids.filtered(lambda e: e.tipo == "exclusao")),
                         1)

    def test_q60_recusa_do_balcao_e_a_do_nucleo(self):
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_inicio_contrato = "
                            "CURRENT_DATE WHERE id = %s", (self.davi.id,))
        self.davi.invalidate_recordset()
        recusa = self.davi.sudo()._gz_recusa_saida()
        self.assertTrue(recusa, "cenário: permanência própria")
        Porta = self.env["gz.recepcao.familia"].sudo()
        self.assertEqual(Porta._gz_janela_sair_proprio(self.unidade, self.vinculo, self.davi)[
            "recusa"], recusa)
        self.assertEqual(Porta._gz_janela_virar_titular(self.unidade, self.vinculo, self.davi)[
            "recusa"], recusa)
