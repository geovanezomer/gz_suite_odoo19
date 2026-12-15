# -*- coding: utf-8 -*-
"""Onda c1 (auditoria funcional 17/10/2026), tarefa FC1 — identidade e duplicidade.

Base dos vermelhos: os roteiros do auditor (`conselho_adesao/aud_func/`). Cada teste falha contra
`c1_base` pelo motivo do achado:

* A1 (S05) — o CPF de quem já tem cadastro virava "cadastro novo" com o cadastro dele: o código ia
  ao número digitado, o termo saía com o nome e o CPF do dono e a aprovação trocava o celular dele
  pelo de quem digitou. Agora prova pelo celular DO CADASTRO; com outro celular, só os dados
  digitados até a aprovação, e o Aprovar não grava nada num cadastro de outro nome sem a
  confirmação da equipe ("É a mesma pessoa — aprovar").
* A5 (S07/S08) — quem recomeça gerava dois pedidos, dois leads e um "falta pouco" depois de
  concluir; o segundo envio do mesmo CPF passava.
* A6 (S03) — titular ativo sem celular (ou com fixo) virava cadastro novo e travava na aprovação.
* M4 (S17) — o limite da conexão contava quem já tinha confirmado o código; a equipe logada no
  balcão caía no limite do aparelho; a mensagem não dava saída.
* M5 (S19) — o mesmo bebê sem CPF, incluído pelo pai e pela mãe, virava dois pacientes calado.
* M6 (S20b) — o mesmo CPF criado no balcão durante o pré-cadastro travava a aprovação.
* M10 (S02) — número sem WhatsApp: "tente de novo" no código e "situação: failed" no convite.
* M12 — um erro no e-mail derrubava prazo, atividade e WhatsApp à equipe.

O WhatsApp é SEMPRE simulado (a resposta do provedor é escolhida por número)."""
import importlib.util
import json
import pathlib
import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor, contato_de_teste

from .test_adesao import CPF_TITULAR, ENVIO, cpf_de_teste
from .test_cadastro_titular import CPF_NOVO, DADOS_TITULAR, _foto, _Pagina
from .termo_assinado import simular_termo_assinado
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.10.0"
            / "post-20-c1-identidade.py")
#: o 400 da Evolution para número sem WhatsApp como o `send_text_safe` devolve: cortado em 120
#: caracteres — na Evolution de verdade o `"exists": false` vem depois do `jid` e fica de fora
SEM_WHATSAPP = {"status": "failed", "error": (
    'Evolution API recusou o envio (400): {"status":400,"error":"Bad Request","response":'
    '{"message":[{"jid":"55489')}
FORA_DO_AR = {"status": "failed", "error": (
    'Evolution API recusou o envio (500): {"status": 500, "error": "Internal Server Error"}')}
LOG_ADESAO = "odoo.addons.gz_clinica_adesao.models.adesao"


def _cpf(base9):
    """Um CPF válido a partir de 9 dígitos (os do auditor: `aud_func/cenario.py`)."""
    d = [int(c) for c in "%09d" % base9]
    for tamanho in (9, 10):
        soma = sum(d[i] * (tamanho + 1 - i) for i in range(tamanho))
        d.append((soma * 10) % 11 % 10)
    return "".join(map(str, d))


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_adesao_fc1_post_20", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc1")
class TestIdentidadeC1(_Pagina, HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.respostas = {}           # final do número → resposta do provedor (padrão: "sent")

        def enviar(env, fone, texto, source=None, **kw):
            self.enviados.append((fone, texto))
            self.chamadas.append(dict(kw, fone=fone, texto=texto, source=source))
            for fim, resposta in self.respostas.items():
                if _digitos(fone).endswith(fim):
                    return dict(resposta)
            return {"status": "sent"}

        trava = patch(ENVIO, side_effect=enviar)
        trava.start()
        self.addCleanup(trava.stop)
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM gz_clinica_adesao")
        self.ultimo_id = self.env.cr.fetchone()[0]

    # ── apoio ──────────────────────────────────────────────────────────
    def _novo_navegador(self):
        self.url_open("/web/session/logout")

    def _pedidos(self, cpf):
        """Os pedidos deste CPF criados no teste (a base pode trazer os de antes)."""
        self.env.invalidate_all()
        return self.Adesao.search([("cpf", "=", _digitos(cpf)), ("id", ">", self.ultimo_id)],
                                  order="id")

    def _identificar(self, cpf):
        r = self._rpc("/adesao/api/identificar", cpf=cpf, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        return r

    def _ate_o_codigo(self, cpf, celular=None):
        """CPF → ("sim" ou o celular digitado) → código. Devolve (identificar, código)."""
        r = self._identificar(cpf)
        c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com", **({"celular": celular} if celular else {}))
        self.assertTrue(c["ok"], c)
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        return r, info

    def _enviar_cadastro(self, nome):
        dados = dict(DADOS_TITULAR, nome=nome, foto_conta=_foto(), foto_documento=_foto(),
                     foto_selfie=_foto())
        r = self._rpc("/adesao/api/titular", dados=dados)
        self.assertTrue(r["ok"], r)
        r = self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        self.assertTrue(r["ok"], r)
        return r

    def _paciente(self, nome, cpf, telefone=False):
        return self.env["res.partner"].create({"name": nome, "is_paciente": True,
                                               "data_nascimento": NASCIMENTO_ADULTO, "vat": cpf,
                                               "phone": telefone})

    def _para_aprovar(self, pedido):
        """O termo assinado é simulado, como nos testes do cadastro (test_cadastro_titular)."""
        pedido.write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(pedido)   # Q59: aprova com o termo assinado
        return pedido

    def _corpos(self, registro):
        registro.invalidate_recordset(["message_ids"])
        return " ".join(registro.message_ids.mapped("body"))

    def _pessoa(self, nome, nascimento="2016-05-10", cpf=False):
        return {"nome": nome, "data_nascimento": fields.Date.to_date(nascimento),
                "parentesco": "filho", "sexo": "F", "cpf": cpf, "telefone": False,
                "email": False, "foto": False,
                # Filiação obrigatória para o dependente que entra pelo site (FF1, 19/10/2026).
                "nome_mae": "Mãe de Teste Souza", "nome_pai": "Pai de Teste Souza"}

    def _inclusao(self, titular, vinculo, estado="identificada", **valores):
        return self.Adesao.create(dict({
            "titular_id": titular.id, "titular_vinculo_id": vinculo.id,
            "convenio_id": vinculo.convenio_id.id,
            "company_id": vinculo.convenio_id.convenio_company_id.id,
            "cpf": _digitos(titular.vat), "estado": estado, "celular": "48999887766",
            "identificada_em": fields.Datetime.now()}, **valores))

    # ── A1: o CPF de quem já tem cadastro ─────────────────────────────────
    def test_a1_cpf_com_cadastro_prova_pelo_celular_do_cadastro(self):
        """S05: o código vai ao celular DO CADASTRO (como na inclusão), sem mostrar dado nenhum
        dele. c1_base: "cadastro novo" (`encontrado` falso) e o código ia ao número digitado."""
        beatriz = self._paciente("Beatriz Celular Beta", CPF_NOVO, "+55 48 99555-0202")
        r = self._identificar(CPF_NOVO)
        self.assertTrue(r["encontrado"], "CPF com cadastro: o código vai ao celular DELE")
        self.assertEqual(r["final"], "0202")
        self.assertNotIn("Beatriz", json.dumps(r))
        c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com")
        self.assertTrue(c["ok"], c)
        self.assertTrue(_digitos(self.enviados[-1][0]).endswith("48995550202"))
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["cadastro"], info)
        self.assertNotIn("Beatriz", json.dumps(info), "nenhum dado do cadastro na página")
        [pedido] = self._pedidos(CPF_NOVO)
        self.assertEqual(pedido.titular_id, beatriz, "provado pelo celular dele: usa o cadastro")
        self.assertFalse(pedido.troca_celular)

    def test_a1_outro_celular_nao_usa_o_cadastro_e_aprovar_pede_confirmacao(self):
        """S05 com "Não tenho mais esse número": o pedido segue como troca de celular, só com os
        dados digitados (o termo não sai com o nome da dona do CPF), e o Aprovar recusa sem
        tocar no cadastro dela. c1_base: o pedido usava o cadastro dela desde o CPF, e a
        aprovação trocava o celular dela pelo de quem digitou."""
        beatriz = self._paciente("Beatriz Celular Beta", CPF_NOVO, "+55 48 99555-0202")
        self._ate_o_codigo(CPF_NOVO, celular="(48) 99666-0505")
        self.assertTrue(_digitos(self.enviados[-1][0]).endswith("48996660505"))
        self._enviar_cadastro("Maria Errou Cpf")
        [pedido] = self._pedidos(CPF_NOVO)
        self.assertNotEqual(pedido.titular_id, beatriz, "outro celular não prova o dono do CPF")
        self.assertEqual(pedido.titular_id.name, "Maria Errou Cpf")
        self.assertTrue(pedido.troca_celular, "chega marcado como troca de celular")
        self.assertEqual(pedido.cadastro_existente_id, beatriz)
        self.assertIn("já tem cadastro", pedido.alertas)
        if pedido.contrato_id:
            partes = " ".join(pedido.contrato_id.parte_ids.mapped("nome"))
            self.assertIn("Maria Errou Cpf", partes)
            self.assertNotIn("Beatriz", partes, "o termo não sai com o nome de outra pessoa")
        self.assertIn('"Maria Errou Cpf"', pedido.gz_titular_divergente)
        self._para_aprovar(pedido)
        with self.assertRaisesRegex(UserError, r'nome digitado.*"Maria Errou Cpf".*'
                                               r'"Beatriz Celular Beta".*encerre'):
            pedido.action_aprovar()
        beatriz.invalidate_recordset()
        self.assertEqual(beatriz.phone, "+55 48 99555-0202", "o celular dela fica")
        self.assertFalse(self.Vinculo.search([("paciente_id", "=", beatriz.id)]),
                         "nenhum vínculo para ela")
        self.assertEqual(pedido.estado, "pendente")

    def test_a1_m6_mesma_pessoa_com_outro_celular_passa_para_o_cadastro(self):
        """O dono do CPF trocou de celular: até a aprovação, só os dados digitados; aprovado (o
        nome confere), o pedido passa para o cadastro dele, com o celular novo, e o contato
        pendente sai. c1_base: o pedido usava o cadastro desde o CPF, antes de qualquer prova."""
        carlos = self._paciente("Carlos Pereira Dias", CPF_NOVO, "+55 48 97777-0000")
        self._ate_o_codigo(CPF_NOVO, celular="(48) 99123-4567")
        self._enviar_cadastro("Carlos Pereira Dias")
        [pedido] = self._pedidos(CPF_NOVO)
        pendente = pedido.titular_id
        self.assertNotEqual(pendente, carlos, "antes da aprovação, só os dados digitados")
        self.assertEqual(carlos.phone, "+55 48 97777-0000")
        self.assertFalse(pedido.gz_titular_divergente, "o nome confere")
        self._para_aprovar(pedido).action_aprovar()
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertEqual(pedido.titular_id, carlos)
        self.assertEqual(pedido.titular_vinculo_id.paciente_id, carlos)
        self.assertTrue(pedido.titular_vinculo_id.ativo)
        self.assertFalse(pendente.active, "o contato criado pelo pedido sai")
        self.assertIn("991234567", _digitos(carlos.phone), "o celular confirmado entra")
        self.assertIn("passou para ele", self._corpos(pedido))

    def test_a1_nome_que_nao_confere_nao_grava_sem_confirmacao(self):
        """Pedido que usa um cadastro existente (provado pelo celular dele, ou de antes desta
        versão) com OUTRO nome digitado: o Aprovar não grava celular nem dados e diz os dois
        nomes; "É a mesma pessoa — aprovar" segue e registra quem confirmou. c1_base: aprovava e
        gravava o celular e o endereço no cadastro da outra pessoa."""
        joana = self._paciente("Joana Prado Lima", CPF_NOVO, "+55 48 97777-0000")
        vinculo = self.Vinculo.with_context(gz_transferencia=marca_do_servidor()).create({
            "paciente_id": joana.id, "convenio_id": self.coop.id, "tipo_titularidade": "titular",
            "numero_identificacao": "123456789", "ativo": False, "aguardando_aprovacao": True})
        foto = _foto().split(",", 1)[1]
        # Obra 0811 (ENG-CONTATO-4): o celular só entra no cadastro com a PROVA do pedido — o
        # código confirmado só neste celular, pelo WhatsApp (`celular_confirmado_wa`, sem e-mail).
        pedido = self.Adesao.create({
            "tipo": "cadastro", "estado": "pendente", "cpf": _digitos(CPF_NOVO),
            "convenio_id": self.coop.id, "company_id": self.unidade.id, "titular_id": joana.id,
            "titular_vinculo_id": vinculo.id, "t_nome": "Carlos Pereira Dias",
            "celular_confirmado_wa": True,
            "celular": "48991234567", "t_cep": "88830000", "t_endereco": "Rua das Flores",
            "t_numero": "120", "t_cidade": "Morro da Fumaça", "t_uf": "SC",
            "foto_conta": foto, "foto_documento": foto, "foto_selfie": foto})
        simular_termo_assinado(pedido)   # Q59: aprova com o termo assinado
        with self.assertRaisesRegex(UserError, r'"Carlos Pereira Dias".*"Joana Prado Lima"'):
            pedido.action_aprovar()
        joana.invalidate_recordset()
        self.assertEqual(joana.phone, "+55 48 97777-0000", "nada gravado sem confirmação")
        self.assertFalse(joana.zip)
        self.assertFalse(vinculo.ativo)
        pedido.action_gz_confirmar_titular()
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(vinculo.ativo)
        self.assertIn("991234567", _digitos(joana.phone), "confirmado: o celular entra")
        self.assertEqual(joana.zip, "88830-000")
        self.assertIn("Confirmado por", self._corpos(pedido))
        self.assertIn("Confirmado por", self._corpos(joana))

    # ── M6: o mesmo CPF criado no balcão ─────────────────────────────────
    def test_m6_paciente_criado_no_balcao_enquanto_o_pedido_espera(self):
        """S20b: a recepção cadastrou a pessoa no balcão enquanto o pré-cadastro esperava. O
        Aprovar usa esse cadastro (vínculos e indicações passam para ele, o contato pendente é
        arquivado, nota no histórico). c1_base: "Já existe um paciente cadastrado com este
        CPF…", sem saída para a secretária."""
        self._ate_o_formulario()
        dependente = {"nome": "Lia Pereira Dias", "data_nascimento": "2016-05-10",
                      "parentesco": "filho", "sexo": "F", "cpf": cpf_de_teste("Lia Pereira Dias"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dados)["ok"])
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[dependente],
                                  aceite=True)["ok"])
        [pedido] = self._pedidos(CPF_NOVO)
        pendente = pedido.titular_id
        balcao = self._paciente("Carlos Pereira Dias", CPF_NOVO, "+55 48 93333-1111")
        self._para_aprovar(pedido).action_aprovar()
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertEqual(pedido.titular_id, balcao, "o cadastro do balcão")
        self.assertEqual(pedido.titular_vinculo_id.paciente_id, balcao)
        self.assertTrue(pedido.titular_vinculo_id.ativo)
        self.assertEqual(pedido.vinculo_ids.titular_id, balcao, "a família vai junto")
        self.assertTrue(pedido.vinculo_ids.ativo)
        self.assertFalse(pendente.active)
        self.assertEqual(balcao.gz_dependente_ids.mapped("name"), ["Lia Pereira Dias"])
        self.assertIn("passou para ele", self._corpos(balcao))

    # ── A5: quem recomeça ────────────────────────────────────────────────
    def test_a5_recomecar_no_mesmo_celular_continua_o_mesmo_pedido(self):
        """S07: fechou a aba e recomeçou (outra sessão), com o código no MESMO celular: continua
        o pedido que tinha, com o que salvou — um pedido, um lead. c1_base: segundo pedido e
        segundo lead, sem os dados salvos."""
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular_parcial", dados={
            "nome": "Carlos Pereira Dias", "nascimento": "1985-04-12", "sexo": "M"})
        [primeiro] = self._pedidos(CPF_NOVO)
        self._novo_navegador()
        _r, info = self._ate_o_codigo(CPF_NOVO, celular="(48) 99123-4567")
        self.assertEqual(info["salvos"]["dados"]["nome"], "Carlos Pereira Dias",
                         "volta com o que já tinha salvo")
        self.assertEqual(self._pedidos(CPF_NOVO), primeiro, "um pedido só")
        self.assertEqual(primeiro.estado, "identificada")
        self.assertEqual(len(self._pedidos(CPF_NOVO).lead_id), 1, "um lead só")
        self.assertIn("Recomeçado", self._corpos(primeiro))
        self.assertTrue(self._rpc("/adesao/api/titular_parcial", dados={"bairro": "Centro"})["ok"],
                        "a página nova segue no mesmo pedido")
        self.env.invalidate_all()
        self.assertEqual(primeiro.t_bairro, "Centro")

    def test_a5_enviou_por_outro_celular_encerra_o_que_parou(self):
        """S07 com outro celular: o pedido que parou no meio se encerra quando o mesmo CPF envia o
        outro — sem "falta pouco para concluir" depois e sem segundo envio pelo link. c1_base: o
        primeiro ficava "Preenchendo", com o lembrete e o envio liberados."""
        self._ate_o_formulario()                       # 1º aparelho: (48) 99123-4567, parou
        [parado] = self._pedidos(CPF_NOVO)
        self._novo_navegador()
        self._ate_o_codigo(CPF_NOVO, celular="(48) 98888-7070")
        self._enviar_cadastro("Carlos Pereira Dias")
        self.env.invalidate_all()
        self.assertEqual(parado.estado, "cancelada", "o que parou se encerra com o envio")
        self.assertIn("seguiu no pedido", parado.motivo_pendencia)
        self.assertFalse(parado.lead_id.active, "o lead dele sai do quadro")
        parado.identificada_em = fields.Datetime.now() - timedelta(hours=1)
        self.Adesao._cron_recuperar()
        self._rodar_fila()
        self.assertFalse(parado.envio_ids.filtered(lambda e: e.momento == "retomada_cadastro"),
                         "nenhum 'falta pouco'")
        self.assertFalse([t for f, t in self.enviados if "991234567" in _digitos(f)
                          and "concluir" in t])
        with self.assertRaisesRegex(UserError, "abra pelo link que chegou no seu WhatsApp"):
            parado._gz_incluir([])

    def test_a5_incluir_recusa_com_outro_pedido_aberto_do_cpf(self):
        """Dois pedidos de inclusão do mesmo CPF: com um já enviado, o outro não envia (diz o
        caminho: o link do WhatsApp) e não recebe o "parou no meio". c1_base: enviava o segundo
        e lembrava o que parou."""
        enviado = self._inclusao(self.titular, self.vinculo, estado="aguardando_assinatura")
        parado = self._inclusao(self.titular, self.vinculo,
                                identificada_em=fields.Datetime.now() - timedelta(hours=1))
        with self.assertRaisesRegex(UserError, r"\(%s\)\. Para ver ou alterar, abra pelo link que "
                                               r"chegou no seu WhatsApp" % re.escape(enviado.name)):
            parado._gz_incluir([self._pessoa("Lia Souza Lima")])
        self.assertFalse(parado.dependente_ids)
        self.assertFalse(parado._gz_programar_retomada(), "nenhum 'falta pouco'")
        self.assertTrue(parado.lembrete_em, "marcado: a rotina não volta a ele")
        self.assertFalse(parado.envio_ids)

    def test_a5_convite_continua_o_pedido_que_parou_pela_pagina(self):
        """O titular parou na página (código no celular DO CADASTRO) e a recepção mandou o
        convite: o link abre o MESMO pedido. c1_base: abria um segundo "Preenchendo"."""
        self._ate_o_codigo(CPF_TITULAR)
        [parado] = self._pedidos(CPF_TITULAR)
        convite, _link = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo,
                                                                          origem="ficha")
        adesao, _token = self.Adesao._gz_abrir_por_convite(convite)
        self.assertEqual(adesao, parado)
        self.assertEqual(self._pedidos(CPF_TITULAR), parado, "um pedido só")
        self.assertEqual(parado.convite_id, convite, "o envio marca o convite como usado")

    # ── A6: titular ativo sem celular ─────────────────────────────────────
    def test_a6_titular_ativo_sem_celular_segue_pela_inclusao(self):
        """S03 (e S02, telefone fixo): o titular ativo deste convênio sem celular no cadastro
        segue pela INCLUSÃO, com "informe o seu celular" e a troca marcada — nenhum vínculo de
        titular novo. c1_base: virava cadastro novo (fotos, selfie, UC) e travava na aprovação;
        com fixo, o código ia para o fixo."""
        for telefone in (False, "(48) 3434-5566"):
            with self.subTest(telefone=telefone):
                self._novo_navegador()
                contato_de_teste(self.titular, phone=telefone)
                titulares = self.Vinculo.search_count([("paciente_id", "=", self.titular.id),
                                                       ("tipo_titularidade", "=", "titular")])
                r = self._identificar(CPF_TITULAR)
                self.assertFalse(r["encontrado"], "sem celular: a página pede o celular")
                self.assertIn("sem um celular", r["aviso"])
                pedido = self._pedidos(CPF_TITULAR)[-1:]
                self.assertEqual(pedido.tipo, "inclusao", "é a família que já existe")
                self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 98888-5555")["ok"])
                self.assertTrue(_digitos(self.enviados[-1][0]).endswith("48988885555"))
                info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
                self.assertTrue(info["ok"], info)
                self.assertFalse(info.get("cadastro"))
                self.assertNotIn("Marina", json.dumps(info), "troca: nenhum dado do cadastro")
                self.env.invalidate_all()
                self.assertTrue(pedido.troca_celular)
                r = self._rpc("/adesao/api/enviar", aceite=True,
                              dependentes=[{"nome": "Lia Souza Lima", "data_nascimento": "2016-05-10",
                                            "parentesco": "filho", "sexo": "F", "cpf": cpf_de_teste("Lia Souza Lima"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}])
                self.assertTrue(r["ok"], r)
                self.assertEqual(self.Vinculo.search_count([
                    ("paciente_id", "=", self.titular.id), ("tipo_titularidade", "=", "titular")]),
                    titulares, "nenhum vínculo de titular novo")
                self.env.invalidate_all()
                self.assertIn(pedido.estado, ("aguardando_assinatura", "pendente"))
                pedido.write({"estado": "cancelada"})       # o próximo caso começa limpo

    # ── M4: limites contra abuso ──────────────────────────────────────────
    def test_m4_conexao_conta_so_quem_nao_confirmou_o_codigo(self):
        """S17 (mutirão): na clínica, todas as recepções saem pelo mesmo IP. Quem confirmou o
        código não conta no limite da conexão, e o bloqueio diz a saída (a recepção da unidade).
        c1_base: contava todos os pedidos da hora e dizia só "Tente de novo mais tarde"."""
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("gz_adesao.limite_ip_hora", "2")
        self._identificar(CPF_NOVO)
        ip = self._pedidos(CPF_NOVO).ip
        for base in (529982801, 529982802, 529982803):   # 3 que já confirmaram o código
            self.Adesao.create({"cpf": _cpf(base), "ip": ip, "estado": "identificada",
                                "tipo": "cadastro", "convenio_id": self.coop.id,
                                "company_id": self.unidade.id})
        self._novo_navegador()
        self._identificar(_cpf(529982804))
        self._novo_navegador()
        r = self._rpc("/adesao/api/identificar", cpf=_cpf(529982805), convenio_id=self.coop.id)
        self.assertFalse(r["ok"], "dois que não confirmaram: o limite de 2 chegou")
        self.assertIn("fale com a recepção: (48) 3434-0000", r["erro"])
        self.assertTrue(r["contato"])

    def test_m4_equipe_logada_fora_do_limite_do_aparelho(self):
        """S17 (balcão): a recepção logada atende uma fila de pessoas no mesmo computador — sem
        o limite do aparelho nem o da conexão (os do CPF continuam). c1_base: no 3º CPF,
        "Muitos CPFs diferentes tentados neste aparelho"."""
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("gz_adesao.limite_sessao_hora", "2")
        icp.set_param("gz_adesao.limite_ip_hora", "2")
        new_test_user(self.env, login="c1_balcao", groups="base.group_user")
        self.authenticate("c1_balcao", "c1_balcao")
        cpfs = [_cpf(base) for base in range(529982811, 529982816)]
        for cpf in cpfs[:4]:
            r = self._rpc("/adesao/api/identificar", cpf=cpf, convenio_id=self.coop.id)
            self.assertTrue(r["ok"], r)
        self._novo_navegador()                            # o celular de alguém, no Wi-Fi
        r = self._rpc("/adesao/api/identificar", cpf=cpfs[4], convenio_id=self.coop.id)
        self.assertFalse(r["ok"], "fora da equipe, o limite da conexão vale")
        self.assertIn("ou fale com a recepção", r["erro"])

    # ── M5: o mesmo bebê sem CPF ──────────────────────────────────────────
    def test_m5_mesmo_bebe_sem_cpf_em_dois_pedidos_avisa_duplicidade(self):
        """S19: mãe e pai, cada um no seu pedido, incluem o mesmo recém-nascido sem CPF. O
        segundo chega com "Possível duplicidade" na linha e em "Para conferir". c1_base: dois
        pacientes, nenhum aviso."""
        mae = self._inclusao(self.titular, self.vinculo)
        hoje = fields.Date.context_today(self.env.user)
        mae._gz_incluir([self._pessoa("Heitor Recém Nascido", hoje)])
        pai_titular, pai_vinculo = self._cenario(self.env, cpf="111.444.777-35", sufixo=" Pai")
        # O pai na MESMA unidade da mãe (o S19: os dois no convênio da unidade A). De outra
        # unidade, o alerta não cita o pedido (1710c, C1-2: `test_c2_reauditoria`).
        pai_vinculo.convenio_id.convenio_company_id = self.unidade
        pai = self._inclusao(pai_titular, pai_vinculo, celular="48999881234")
        pai._gz_incluir([self._pessoa("HEITOR RECEM  NASCIDO", hoje)])
        linha = pai.dependente_ids
        self.assertIn("Possível duplicidade", linha.motivo or "")
        self.assertIn("Possível duplicidade", pai.alertas or "")
        self.assertIn(mae.name, pai.alertas)
        self.assertNotIn("Possível duplicidade", mae.alertas or "", "o primeiro não tinha com quem")

    # ── M10: número sem WhatsApp ──────────────────────────────────────────
    def test_m10_numero_sem_whatsapp_diz_a_saida_e_nao_tente_de_novo(self):
        """S02: o número sem WhatsApp não manda "tentar de novo": o do cadastro leva a "Não tenho
        mais esse número"; o digitado, a outro número. O provedor fora do ar continua "tente de
        novo". c1_base: "Tente de novo em alguns minutos" nos dois."""
        # FW2: o código vai também pelo e-mail — aqui o e-mail também falha (nada saiu)
        email_fora = patch("odoo.addons.gz_sign.models.gz_sign_codigo_canais.GzSignCodigoCanal._gz_email_despachar",
                   return_value={"ok": False, "fila": True, "erro": "FW2: e-mail fora"})
        email_fora.start()
        self.addCleanup(email_fora.stop)
        self.respostas["999887766"] = SEM_WHATSAPP
        self.assertTrue(self._identificar(CPF_TITULAR)["encontrado"])
        c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com")
        self.assertFalse(c["ok"])
        self.assertIn("não tem WhatsApp", c["erro"])
        self.assertIn("Não tenho mais esse número", c["erro"])
        self.assertIn("(48) 3434-0000", c["erro"])
        self.assertNotIn("Tente de novo", c["erro"])
        self.respostas["988881212"] = SEM_WHATSAPP
        c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 98888-1212")
        self.assertIn("Este número não tem WhatsApp", c["erro"])
        self.assertNotIn("Tente de novo", c["erro"])
        self.respostas["988881313"] = FORA_DO_AR
        c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 98888-1313")
        # FW2b (FW2-M1): CPF com cadastro — a frase não diz nada do cadastro, e manda tentar depois
        self.assertIn("Procure a recepção da sua unidade ou tente mais tarde", c["erro"],
                      "fora do ar: tentar adianta")

    def test_m10_convite_para_numero_sem_whatsapp_diz_ligar(self):
        """S02b: o convite da ficha a quem não tem WhatsApp diz para ligar, em palavras; o fixo
        nem vai ao provedor. c1_base: "O WhatsApp não enviou agora (situação: failed). Tente de
        novo mais tarde.", e o fixo ia ao provedor."""
        self.respostas["999887766"] = SEM_WHATSAPP
        r = self.titular.action_gz_enviar_link_inclusao()
        mensagem = r["params"]["message"]
        self.assertIn("não tem WhatsApp", mensagem)
        self.assertIn("ligue", mensagem)
        self.assertNotIn("situação", mensagem)
        self.assertNotIn("Tente de novo", mensagem)
        contato_de_teste(self.titular, phone="(48) 3434-5566")
        antes = len(self.chamadas)
        with self.assertRaisesRegex(UserError, "fixo, sem WhatsApp: ligue"):
            self.titular.action_gz_enviar_link_inclusao()
        self.assertEqual(len(self.chamadas), antes, "o fixo nem vai ao provedor")

    # ── M12: o e-mail não derruba o resto ─────────────────────────────────
    def test_m12_falha_do_email_nao_derruba_prazo_atividade_e_whatsapp(self):
        """Template de e-mail editado com expressão inválida: o pedido fica com prazo, atividade
        e WhatsApp à equipe, e a falha vai para o histórico. c1_base: um savepoint para tudo — o
        pedido ficava sem nada, só com o log."""
        responsavel = new_test_user(self.env, login="c1_responsavel", groups="base.group_user",
                                    company_id=self.unidade.id,
                                    company_ids=[(6, 0, self.unidade.ids)])
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, responsavel.ids)]
        pedido = self.Adesao.create({
            "tipo": "cadastro", "estado": "pendente", "cpf": _digitos(CPF_NOVO),
            "convenio_id": self.coop.id, "company_id": self.unidade.id,
            "t_nome": "Carlos Pereira Dias", "enviada_em": fields.Datetime.now()})
        classe = type(self.env["gz.clinica.adesao"])
        with patch.object(classe, "_gz_avisar_por_email",
                          side_effect=ValueError("template quebrado")), mute_logger(LOG_ADESAO):
            pedido._gz_avisar_envio()
        self.env.invalidate_all()
        self.assertTrue(pedido.prazo_em, "o prazo continua")
        self.assertTrue(pedido.activity_ids.filtered(lambda a: a.user_id == responsavel),
                        "a atividade continua")
        self.assertTrue(pedido.envio_ids.filtered(lambda e: e.momento == "resp_conferir"),
                        "o WhatsApp à equipe continua na fila")
        self.assertIn("não saiu", self._corpos(pedido))

    # ── Migração ──────────────────────────────────────────────────────────
    def test_migracao_encerra_o_preenchendo_de_quem_ja_enviou(self):
        """Os "Preenchendo" que já estão na base com outro pedido enviado do mesmo CPF se encerram
        na atualização (nada mais muda). c1_base: a migração não existia."""
        enviado = self._inclusao(self.titular, self.vinculo, estado="pendente")
        parado = self._inclusao(self.titular, self.vinculo)
        sozinho = self.Adesao.create({"cpf": _digitos(CPF_NOVO), "estado": "identificada",
                                      "tipo": "cadastro", "convenio_id": self.coop.id,
                                      "company_id": self.unidade.id})
        modulo = _migracao()
        modulo.migrate(self.env.cr, "19.0.5.9.0")
        self.env.invalidate_all()
        self.assertEqual(parado.estado, "cancelada")
        self.assertIn(enviado.name, parado.motivo_pendencia)
        self.assertEqual(enviado.estado, "pendente")
        self.assertEqual(sozinho.estado, "identificada", "sem outro pedido, fica")
        modulo.migrate(self.env.cr, "19.0.5.9.0")             # idempotente
        self.assertEqual(parado.estado, "cancelada")
