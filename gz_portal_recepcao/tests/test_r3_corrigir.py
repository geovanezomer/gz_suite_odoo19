# -*- coding: utf-8 -*-
"""R3 — Corrigir (o associado está no balcão) e a regra de vigência, de ponta a ponta, com os
termos REAIS: a recepcionista corrige pela página (revisar → confirmar com o antes → depois), o termo
novo nasce COMPLETO, o assinado continua valendo até o novo ser assinado e então vira "Substituído"
(guardado, íntegro), o aceite do vínculo passa ao termo novo; a PESSOA vê "Confira o que mudou" e
assina com um código NOVO; recusa/abandono do novo mantém o antigo e os 30 dias não derrubam o
pedido.

Vermelhos: todos (na `r2` as rotas, os campos e a regra não existem)."""
import base64
import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, jpeg
from .comum_r3 import _R3


@tagged("post_install", "-at_install", "gz_up_fr3", "gz_portal_recepcao")
class TestR3Corrigir(_R3, HttpCase):

    def _termos(self, pedido):
        return pedido._gz_termos_todos()

    def test_corrigir_de_ponta_a_ponta(self):
        pedido = self._cadastro_assinado()
        antigo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        self.assertEqual(len(antigo), 1)
        vinculo = pedido.titular_vinculo_id
        self.assertEqual(vinculo.aceite_estado, "aceito")
        prova_antiga = vinculo.aceite_documento
        # a página: o CPF e o celular travados, o "Como confirmou?"
        html = self.url_open(AREA + "/pedido/%d/corrigir" % pedido.id).text
        # obra 0811 (O7): só o CPF fica travado (o celular e o e-mail mudam antes da assinatura,
        # pelo slot do R-SEG; depois de assinado, ele diz por onde)
        for esperado in ("Corrigir dados de", "CPF do titular",
                         "Não pode ser alterado aqui", "Como você confirmou o dado certo?",
                         "Documento original apresentado no balcão", "Revisar a correção",
                         'name="dep_cpf"'):
            self.assertIn(esperado, html)
        self.assertNotIn('name="cpf"', html)
        self.assertNotIn('name="celular"', html)
        # revisar: o antes → depois do SERVIDOR
        revisao, confirmacao = self._corrigir(pedido, nome="Carlos Pereira Dias Souza",
                                              deps={0: {"data_nascimento": "2016-06-10"}},
                                              cpf="111.444.777-35", celular="(48) 90000-0000")
        texto = revisao.text
        for esperado in ("Corrigir os dados e gerar um novo termo?", "Carlos Pereira Dias",
                         "Carlos Pereira Dias Souza", "10/05/2016", "10/06/2016",
                         "será <b>substituído</b>", "Confirmado por: Documento original",
                         "Corrigir e mandar assinar", "Voltar e editar"):
            self.assertIn(esperado, texto)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        self.assertIn("/contrato/%d" % pedido.id, confirmacao.headers["Location"])
        self.assertIn("aviso=corrigido", confirmacao.headers["Location"])
        pedido.invalidate_recordset()
        antigo.invalidate_recordset()
        # o CPF e o celular do titular não mudam (o formulário nem os lê)
        self.assertEqual(pedido.cpf, "39053344705")
        self.assertEqual(pedido.celular, "48991234567")
        self.assertEqual(pedido.t_nome, "Carlos Pereira Dias Souza")
        # o antigo: assinado, íntegro, vale até o novo ser assinado
        self.assertEqual(antigo.estado, "assinado")
        self.assertEqual(antigo.gz_rc_vigencia, "em_substituicao")
        self.assertNotIn(antigo, pedido._gz_termos())
        novo = pedido._gz_termo_para_assinar()
        self.assertTrue(novo)
        self.assertEqual(antigo.gz_rc_substituto_id, novo)
        self.assertTrue(novo._gz_eh_adesao(), "o termo novo é a adesão COMPLETA")
        self.assertEqual(set(novo.dependente_vinculo_ids.ids),
                         set(pedido.dependente_ids.filtered(lambda l: l.situacao == "aguardando")
                             .vinculo_id.ids))
        self.assertEqual(pedido.estado, "aguardando_assinatura")
        self.assertFalse(pedido.autenticado_em, "o código de antes não vale para o termo novo")
        self.assertEqual(vinculo.aceite_documento, prova_antiga, "o aceite ainda é o do assinado")
        with self.assertRaises(UserError, msg="E4: a aprovação espera o termo novo"):
            pedido.sudo().action_aprovar()
        # o registro da correção (imutável) e o histórico
        correcao = pedido.gz_rc_correcao_ids
        self.assertEqual(len(correcao), 1)
        self.assertEqual(correcao.origem, "recepcao")
        self.assertEqual(correcao.como, "Documento original apresentado no balcão")
        rotulos = {(m["quem"], m["rotulo"]): (m["antes"], m["depois"]) for m in correcao.mudancas}
        self.assertEqual(rotulos[("Titular", "Nome")],
                         ("Carlos Pereira Dias", "Carlos Pereira Dias Souza"))
        self.assertEqual(rotulos[("Dependente Lia", "Nascimento")], ("10/05/2016", "10/06/2016"))
        with self.assertRaises(UserError):
            correcao.sudo().write({"como": "outro"})
        corpos = " | ".join(pedido.message_ids.mapped(lambda m: m.body or ""))
        self.assertIn("Corrigido na recepção por Rosana Corrige", corpos)
        self.assertIn("confirmado: Documento original apresentado no balcão", corpos)
        # a lista: Esperando — Reassinatura
        lista = self.url_open(AREA + "?aba=esperando&filtro=reassinatura").text
        self.assertIn("Termo corrigido aguardando a nova assinatura", lista)
        # a mensagem da correção sai na hora, com "Não pediu esta correção?"
        mensagem = self._como_pessoa(trecho="corrigiu o seu")
        self.assertIn("Não pediu esta correção?", mensagem)
        self.assertNotIn("Souza", mensagem.split("(")[1].split(")")[0],
                         "a mensagem leva os rótulos do que mudou, não os valores")
        # a PESSOA: "Confira o que mudou" e um código NOVO
        revisar = self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertEqual(revisar["mudou_titulo"], "Confira o que mudou")
        self.assertIn("corrigiu o seu cadastro", revisar["mudou_texto"])
        self.assertIn("O termo anterior vale até você assinar este", revisar["mudou_nota"])
        mudou = {m["rotulo"]: (m["antes"], m["depois"]) for m in revisar["mudou"]}
        self.assertEqual(mudou["Nome"], ("Carlos Pereira Dias", "Carlos Pereira Dias Souza"))
        self.assertTrue(revisar["mudou_aviso"]["url"])
        # assinado o novo: o antigo vira "Substituído"; o aceite passa ao novo
        antigo.invalidate_recordset()
        novo.invalidate_recordset()
        vinculo.invalidate_recordset()
        self.assertEqual(novo.estado, "assinado")
        self.assertEqual(antigo.gz_rc_vigencia, "substituido")
        self.assertTrue(antigo.gz_rc_substituido_em)
        self.assertEqual(antigo.estado, "assinado", "o antigo continua íntegro")
        self.assertTrue(antigo.request_id.documento_assinado)
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertIn(novo.name, vinculo.aceite_evidencia)
        self.assertNotEqual(vinculo.aceite_documento, prova_antiga)
        self.assertIn("Substituído por %s" % novo.name, str(pedido.termos_html))
        self.assertEqual(pedido.estado, "pendente")
        # a recepção aprova: o aceite fica o do termo novo (H8) e a multa existe
        self._como(self.recep)
        ficha = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertIn("Substituído por", ficha)
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""), resposta.text[-800:])
        vinculo.invalidate_recordset()
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertIn(novo.name, vinculo.aceite_evidencia)
        # CLI-5 (pacote 0811p, Q7): nos 7 dias da assinatura não há multa — a saída depois deles
        self.assertGreater(vinculo.gz_calcular_multa(
            self.unidade._gz_hoje() + timedelta(days=10))[0], 0)

    def test_uc_mudou_exige_a_conta_nova(self):
        pedido = self._cadastro_assinado()
        foto_antes = pedido.foto_conta
        revisao, confirmacao = self._corrigir(pedido, uc="987654321")
        self.assertIsNone(confirmacao)
        self.assertIn("A UC mudou: tire a foto da conta de luz nova", revisao.text)
        revisao, confirmacao = self._corrigir(pedido, uc="987654321", foto=True)
        self.assertIn("UC", revisao.text)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        pedido.invalidate_recordset()
        self.assertEqual(pedido.t_uc, "987654321")
        self.assertNotEqual(pedido.foto_conta, foto_antes, "a foto da conta nova entrou")
        self.assertEqual(pedido.titular_vinculo_id.numero_identificacao, "987654321")

    def test_como_confirmou_e_alguma_mudanca_obrigatorios(self):
        pedido = self._cadastro_assinado()
        revisao, _c = self._corrigir(pedido, como="", nome="Carlos Pereira Dias Souza")
        self.assertIn("Diga como você confirmou o dado certo", revisao.text)
        revisao, _c = self._corrigir(pedido)
        self.assertIn("Altere pelo menos um campo", revisao.text)
        self.assertFalse(pedido.gz_rc_correcao_ids)

    def test_regra_do_site_vale_na_correcao(self):
        pedido = self._cadastro_assinado()
        revisao, _c = self._corrigir(pedido, deps={1: {"cpf": ""}})
        self.assertIn("a partir de 18 anos, o CPF é obrigatório", revisao.text)
        revisao, _c = self._corrigir(pedido, nascimento="2015-01-01")
        self.assertIn("maior de idade", revisao.text)

    def test_versao_vista_recusa_o_pedido_que_mudou(self):
        pedido = self._cadastro_assinado()
        caminho = AREA + "/pedido/%d/corrigir" % pedido.id
        _h, _c, _a, versao = self._form(caminho)
        pedido.sudo().write({"t_bairro": "Bairro Que Mudou"})
        revisao, confirmacao = self._corrigir(pedido, versao=versao,
                                              nome="Carlos Pereira Dias Souza")
        self.assertIsNone(confirmacao)
        self.assertIn("O pedido mudou", revisao.text)
        self.assertFalse(pedido.gz_rc_correcao_ids)

    def test_recusa_do_novo_mantem_o_antigo_e_30_dias_nao_derrubam(self):
        pedido = self._cadastro_assinado()
        antigo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        vinculo = pedido.titular_vinculo_id
        evidencia = vinculo.aceite_evidencia
        _r, confirmacao = self._corrigir(pedido, nome="Carlos Pereira Dias Souza")
        self.assertEqual(confirmacao.status_code, 303)
        novo = pedido._gz_termo_para_assinar()
        # o associado recusa o termo corrigido
        novo.sudo()._gz_interno().write({"estado": "recusado"})
        pedido.invalidate_recordset()
        antigo.invalidate_recordset()
        self.assertEqual(antigo.estado, "assinado")
        self.assertEqual(antigo.gz_rc_vigencia, "em_substituicao")
        self.assertEqual(vinculo.aceite_evidencia, evidencia, "o aceite não mudou")
        self.assertEqual(pedido.termo_alerta, "recusado")
        self.assertIn("continua valendo", pedido._gz_situacao_termo(antigo))
        corpos = " | ".join(pedido.message_ids.mapped(lambda m: m.body or ""))
        self.assertIn("continua valendo", corpos)
        # 31 dias depois, as rotinas não encerram quem já assinou
        passado = fields.Datetime.now() - timedelta(days=40)
        pedido.sudo().write({"enviada_em": passado, "alterada_em": passado})
        self.env.cr.execute("UPDATE gz_clinica_adesao_envio SET create_date = %s WHERE adesao_id = %s",
                            (passado, pedido.id))
        self.env["gz.clinica.adesao"].sudo()._cron_encerrar_sem_assinatura()
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "pendente", "CT1: o pedido de quem assinou não cai")
        # o termo novo (Reenviar) volta a ser o substituto
        pedido.sudo()._gz_novo_termo()
        terceiro = pedido._gz_termo_para_assinar()
        antigo.invalidate_recordset()
        self.assertEqual(antigo.gz_rc_substituto_id, terceiro)
        self.assertEqual(antigo.gz_rc_vigencia, "em_substituicao")

    def test_termo_novo_que_nao_nasce_nao_muda_nada(self):
        pedido = self._cadastro_assinado()
        antigo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("gz_termos.adesao_modelo_id", "0")
        _r, confirmacao = self._corrigir(pedido, nome="Carlos Pereira Dias Souza")
        self.assertEqual(confirmacao.status_code, 200)
        self.assertIn("O termo corrigido não pôde ser gerado", confirmacao.text)
        pedido.invalidate_recordset()
        antigo.invalidate_recordset()
        self.assertEqual(pedido.t_nome, "Carlos Pereira Dias")
        self.assertFalse(antigo.gz_rc_vigencia)
        self.assertFalse(pedido.gz_rc_correcao_ids)
        self.assertEqual(pedido.estado, "pendente")

    def test_inclusao_corrige_o_dependente_e_o_termo_novo_e_completo(self):
        dados = self._dados(cpf=self.titular.vat, celular="(48) 99988-7766")
        resposta = self._enviar(dados, fotos=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            [("titular_id", "=", self.titular.id)], order="id desc", limit=1)
        self.assertEqual(pedido.tipo, "inclusao")
        self.enviados.clear()
        self._rodar_fila()
        textos = [t for f, t in self.enviados if "/adesao/r/" in t]
        self.assertTrue(textos)
        link = re.search(r"/adesao/r/\S+", textos[-1]).group(0).rstrip(".")
        self.opener.cookies.clear()
        self.authenticate(None, None)
        self.url_open(link)
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self._como(self.recep)
        antigo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        self.assertTrue(antigo)
        html = self.url_open(AREA + "/pedido/%d/corrigir" % pedido.id).text
        self.assertNotIn('name="nome"', html, "o titular ativo: os dados são os do cadastro")
        _r, confirmacao = self._corrigir(pedido, deps={0: {"nome": "Lia Pereira Dias Neta"}})
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        novo = pedido._gz_termo_para_assinar()
        antigo.invalidate_recordset()
        self.assertEqual(antigo.gz_rc_substituto_id, novo)
        self.assertEqual(len(novo.dependente_vinculo_ids), 2, "o termo novo com todos")

    def test_corrigir_so_o_pedido_da_unidade(self):
        pedido = self._cadastro_assinado()
        self.assertEqual(self.url_open(AREA + "/pedido/%d/corrigir" % pedido.id).status_code, 200,
                         "o pedido da unidade abre")
        self.assertEqual(self.url_open(AREA + "/pedido/%d/corrigir" % (pedido.id + 100000)
                                       ).status_code, 404)
        outra = self.env["res.company"].create({"name": "Outra unidade R3", "gz_rc_ligada": True})
        pedido.sudo().company_id = outra
        self.assertEqual(self.url_open(AREA + "/pedido/%d/corrigir" % pedido.id).status_code, 404)
        self.assertEqual(self.url_open(AREA + "/pedido/%d/devolver" % pedido.id).status_code, 404)
