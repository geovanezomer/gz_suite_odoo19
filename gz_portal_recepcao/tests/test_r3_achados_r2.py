# -*- coding: utf-8 -*-
"""FR3 — os achados das auditorias do `r2`, corrigidos pela causa (decisões do conselho, 22/10):

Segurança R2
* R2-M1: no Contrato de Dependentes, o celular de usuário (interno ou da área) é recusado; o de
  OUTRO contato segue com aviso (obra 0811, Q3); a A9 continua, e o pedido preenchido e aprovado
  pela mesma pessoa fica marcado (relatório semanal, R4);
* R2-B1: CPF com pedido ou cadastro de OUTRA unidade → a mensagem genérica (sem o número do pedido
  nem o final do celular de lá); as recusas contam no teto por hora;
* R2-B2: "Não fui eu" descarta no ato as mensagens abertas ao número do pedido (a cópia do termo
  inclusive), e a fila recusa qualquer envio novo ao solicitante do pedido bloqueado.

Auditoria funcional R2
* "Reenviar o link" das fotos de quem escolheu "Enviar depois" manda uma mensagem NOVA (chave
  própria por reenvio); "reenviado" e a trava de 10 minutos só quando ela nasceu;
* "Conversar no WhatsApp" abre no computador: a CSP libera o `api.whatsapp.com` (o `wa.me`
  redireciona para ele);
* (baixo) a observação do "Pedir nova foto" vira frase própria na mensagem.

E o item 5 da FR3: o CPF do relatório de inclusão com a máscara da área ("***.533.447-**").

Vermelhos: todos (na `r2` nenhum destes comportamentos existe)."""
import re

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, ATO, CSRF
from .comum_r3 import CELULAR, _R3
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_up_fr3", "gz_portal_recepcao")
class TestR3AchadosR2(_R3, HttpCase):

    # ── R2-M1 ───────────────────────────────────────────────────────────
    def test_m1_celular_da_recepcionista_recusado_o_compartilhado_segue_com_aviso(self):
        """R2-M1 com a regra única do núcleo (obra 0811, Q3 — ENG-CONTATO §2.9, PRD H5/H6): o
        celular de alguém da EQUIPE continua recusado (o texto do núcleo); o de OUTRO contato da
        base (o casal com o mesmo celular) SEGUE, com o aviso na conferência. Era: os dois
        recusados ("Este celular já está em outro cadastro")."""
        self.recep.partner_id.sudo().phone = "+55 48 99777-1234"
        resposta = self._enviar(self._dados(celular="(48) 99777-1234"))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Este celular é de alguém da equipe. Use o celular da própria pessoa.",
                      resposta.text)
        self.assertFalse(self._pedido())
        # o de outro paciente (o mesmo número sem o 9 e com o 55 também é ele): segue, com aviso
        self.env["res.partner"].create({"name": "Outra Pessoa Da Base", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "phone": "+55 48 9123-4567"})
        resposta = self._enviar()
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido = self._pedido()
        self.assertTrue(pedido)
        self.assertIn("Este celular também é usado por Outra", pedido.sudo().alertas or "")

    def test_m1_preenchido_e_aprovado_pela_mesma_pessoa_fica_marcado(self):
        pedido = self._cadastro_assinado()
        self.assertEqual(pedido.gz_rc_preenchido_por_id, self.recep)
        self._aprovar_na_area(pedido)
        self.assertEqual(pedido.estado, "concluida", "a A9 continua")
        self.assertTrue(pedido.gz_rc_mesma_pessoa)
        corpos = " | ".join(pedido.message_ids.mapped(lambda m: m.body or ""))
        self.assertIn("preenchido e aprovado pela mesma pessoa", corpos)

    # ── R2-B1 ───────────────────────────────────────────────────────────
    def test_b1_outra_unidade_mensagem_generica_e_recusa_conta_no_teto(self):
        outra = self.env["res.company"].create({"name": "Unidade B (r3)"})
        pedido_b = self.env["gz.clinica.adesao"].sudo().create({
            "cpf": "39053344705", "company_id": outra.id, "convenio_id": self.coop.id,
            "tipo": "cadastro", "estado": "pendente", "enviada_em": fields.Datetime.now()})
        resposta = self._enviar()
        self.assertIn("já tem cadastro ou pedido em outra unidade", resposta.text)
        self.assertNotIn(pedido_b.name, resposta.text)
        pedido_b.write({"estado": "cancelada"})
        # cadastro de outra unidade com outro celular: nada de lá (nem o final)
        self.env["res.partner"].create({"name": "Carlos Pereira Dias", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": "390.533.447-05", "phone": "+55 48 99700-0002",
                                        "company_id": outra.id})
        resposta = self._enviar()
        self.assertIn("já tem cadastro ou pedido em outra unidade", resposta.text)
        self.assertNotIn("0002", resposta.text)
        negados = self.env["gz.recepcao.log"].sudo().search_count(
            [("usuario_id", "=", self.recep.id), ("ato", "=", "contrato_negado")])
        self.assertEqual(negados, 2, "cada recusa fica no registro")
        Log = self.env["gz.recepcao.log"].sudo()
        Log.create([{"ato": "contrato_negado", "usuario_id": self.recep.id,
                     "data": fields.Datetime.now()} for _i in range(28)])
        resposta = self._enviar()
        self.assertIn("Muitos contratos enviados nesta hora", resposta.text)

    # ── R2-B2 ───────────────────────────────────────────────────────────
    def test_b2_nao_fui_eu_cala_a_fila(self):
        pedido = self._cadastro_assinado()
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        copia = pedido._gz_avisar("termo_copia", chave="termo_copia:teste-r3",
                                  contexto={"contrato_id": pedido._gz_termos()[:1].id})
        self.assertEqual(copia.estado, "pendente")
        html = self.url_open(AREA + "/pedido/%d/nao_fui_eu" % pedido.id).text
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/nao_fui_eu" % pedido.id, data={
                "csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1)},
                allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        copia.invalidate_recordset()
        self.assertEqual(copia.estado, "cancelado")
        self.assertIn("Não fui eu", copia.erro)
        # um envio novo ao número do pedido bloqueado: a fila recusa, com o motivo
        novo = pedido._gz_avisar("documento_pedido", chave="documento_pedido:depois-do-bloqueio")
        self.assertIn("bloqueado pela recepção", novo._gz_por_que_nao_vale())
        self.enviados.clear()
        self._rodar_fila()
        self.assertFalse([t for f, t in self.enviados if "991234567" in re.sub(r"\D", "", f)])
        self.assertFalse(Envio.search_count([("adesao_id", "=", pedido.id),
                                             ("estado", "=", "enviado"),
                                             ("id", ">=", copia.id)]))

    # ── auditoria funcional: reenviar as fotos ───────────────────────────
    def test_reenviar_o_link_das_fotos_manda_mensagem_nova(self):
        resposta = self._enviar(fotos=False)
        self.assertEqual(resposta.status_code, 303)
        pedido = self._pedido()
        self._como_pessoa()
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="depois")["ok"])
        self.enviados.clear()
        self._rodar_fila()
        self.assertEqual(len([t for _f, t in self.enviados if "/adesao/documentos/" in t]), 1)
        self._como(self.recep)
        # FR15: assinado sem as fotos → "Para conferir", com o que falta
        lista = self.url_open(AREA + "?aba=conferir").text
        self.assertIn(pedido.name, lista)
        self.assertNotIn(pedido.name, self.url_open(AREA + "?aba=esperando").text)

        def reenviar():
            html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
            with mute_logger(*SILENCIO):
                return self.url_open(AREA + "/pedido/%d/reenviar" % pedido.id, data={
                    "csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1)},
                    allow_redirects=False)
        resposta = reenviar()
        self.assertIn("aviso=reenviado", resposta.headers.get("Location", ""), resposta.text[-600:])
        self.enviados.clear()
        self._rodar_fila()
        self.assertEqual(len([t for _f, t in self.enviados if "/adesao/documentos/" in t]), 1,
                         "o reenvio manda uma mensagem NOVA com o link")
        self.assertIn("há menos de 10 minutos", reenviar().text)
        # com a mensagem desligada na unidade, nada nasce: não diz "reenviado" nem trava
        self.env["gz.recepcao.log"].sudo().search(
            [("pedido_id", "=", pedido.id), ("ato", "=", "reenviou")]).with_context(
            gz_rc_expurgo=True)._write({"data": fields.Datetime.now().replace(year=2020)})
        Mensagem = self.env["gz.clinica.adesao.mensagem"].sudo()
        config = Mensagem.search([("company_id", "=", self.unidade.id),
                                  ("momento", "=", "documentos_faltam")], limit=1)
        if config:
            config.write({"ativo": False})
        else:
            Mensagem.create({"company_id": self.unidade.id, "momento": "documentos_faltam",
                             "ativo": False})
        resposta = reenviar()
        self.assertIn("A mensagem com o link não saiu", resposta.text)
        self.assertEqual(self.env["gz.recepcao.log"].sudo().search_count(
            [("pedido_id", "=", pedido.id), ("ato", "=", "reenviou"),
             ("data", ">", fields.Datetime.now().replace(year=2021))]), 0)

    # ── auditoria funcional: WhatsApp no computador ─────────────────────
    def test_csp_libera_o_whatsapp_do_computador(self):
        pedido = self._cadastro_assinado()
        resposta = self.url_open(AREA + "/pedido/%d" % pedido.id)
        csp = resposta.headers["Content-Security-Policy"]
        acao = [d for d in csp.split(";") if d.strip().startswith("form-action")][0]
        self.assertIn("https://wa.me", acao)
        self.assertIn("https://api.whatsapp.com", acao)

    # ── (baixo) a observação do "Pedir nova foto" como frase ─────────────
    def test_observacao_do_pedir_foto_vira_frase(self):
        pedido = self._cadastro_assinado()
        html = self.url_open(AREA + "/pedido/%d/foto_nova" % pedido.id).text
        with mute_logger(*SILENCIO):
            self.url_open(AREA + "/pedido/%d/foto_nova" % pedido.id, data={
                "csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                "foto_conta": "1", "observacao": "a foto saiu cortada"})
        envio = pedido.envio_ids.filtered(lambda e: e.momento == "documento_pedido")[-1:]
        self.assertEqual(envio.contexto.get("observacao"), "A foto saiu cortada.")

    # ── item 5: o CPF do relatório (O10: inteiro, como na área) ─────────────
    def test_cpf_do_relatorio_com_a_mascara_da_area(self):
        pedido = self._cadastro_assinado()
        self._aprovar_na_area(pedido)
        hoje = self.unidade._gz_hoje()
        linhas = self.env["gz.recepcao.relatorio"]._gz_linhas(
            self.unidade, self.coop, hoje.replace(day=1) if hoje.day > 1 else hoje, hoje)
        do_carlos = [l for l in linhas if "Carlos" in (l.get("titular") or "")]
        self.assertTrue(do_carlos, linhas)
        # O10 (dono, 08/11 22:19): o relatório da cooperativa sai SEM máscara (antes: "***.533.447-**")
        self.assertNotIn("*", do_carlos[0]["cpf"])
        self.assertRegex(do_carlos[0]["cpf"], r"^\d{3}\.533\.447-\d{2}$")
        self.assertNotIn(CELULAR, str(linhas))
