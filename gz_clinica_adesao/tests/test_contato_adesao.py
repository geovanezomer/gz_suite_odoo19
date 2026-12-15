# -*- coding: utf-8 -*-
"""Obra 0811, lote N2b: a troca de contato no autoatendimento.

PLANO §3.4; ENG-CONTATO §2.4, §2.6 (a prova do pedido), §2.10; BUG-04 (número errado), BUG-08
(falecimento), BUG-11, BUG-12 (destino = o cadastro no pedido de titular ativo); SEG-2 (as
credenciais do pedido caem na troca), SEG-3 (o celular de alguém da equipe continua recusado);
O7 do dono (08/11 22:22: antes da assinatura, a recepção corrige o contato do pedido).

Todos ficam vermelhos no código de antes do N2b (a suíte com o núcleo do N1a): a troca não
derrubava nada do pedido, a fila e o código saíam para o número errado e para quem faleceu, a
aprovação gravava o celular direto (a trava do núcleo recusa) e o pedido de titular ativo seguia o
celular que guardou.
"""
import base64
import re
import secrets
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import (
    GzClinicaTestCase, contato_de_teste, marca_do_servidor)
from odoo.addons.gz_sign import log_tokens

from .test_adesao import ENVIO, _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from .test_c2_reauditoria import _Assinatura
from .test_cadastro_titular import CPF_NOVO, DADOS_TITULAR
from .test_jornada import NAVEGADOR as CHROME, _Jornada
from ..models.cadastro import CANAL_EQUIPE
from ..models.edicao import GzClinicaAdesaoEdicao
from .fabrica import simular_termo_assinado
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

NOVO = "48988776655"
ANTIGO = "48999887766"          # o celular do cadastro de `_cenario` (+55 48 99988-7766)
NAVEGADOR = "Mozilla/5.0 (N2b)"


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _prova(celular=None, email=None):
    """A prova que só o servidor monta (`_gz_prova_do_*`) — aqui para arranjar a troca de contato
    já confirmada (o núcleo confere que ela cobre o que muda)."""
    return {"ref": "teste,1", "nome": "TESTE", "texto": "prova de teste",
            "celular": celular, "email": email}


class _Contato(_Base):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        self.titular, self.vinculo = self._cenario(self.env)
        self.coop = self.vinculo.convenio_id
        self.unidade = self.coop.convenio_company_id
        self.unidade.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
        self.admin = self.env.ref("base.user_admin")
        self.enviados = []
        fila = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                     self.enviados.append((fone, texto)) or {"status": "sent"})
        fila.start()
        self.addCleanup(fila.stop)
        # o WhatsApp DIRETO do núcleo (código da troca, aviso ao contato antigo)
        self.diretos = []
        direto = patch.object(type(self.env["gz.clinica.contato.troca"]), "_gz_whatsapp",
                              lambda _troca, fone, texto: self.diretos.append((fone, texto))
                              or {"ok": True, "motivo": ""})
        direto.start()
        self.addCleanup(direto.stop)

    def _pedido(self, **vals):
        """Um pedido de inclusão ABERTO da titular (o celular do pedido é o do cadastro)."""
        return self.env["gz.clinica.adesao"].sudo().create(dict({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.coop.id, "company_id": self.unidade.id, "cpf": "52998224725",
            "tipo": "inclusao", "estado": "aguardando_assinatura", "celular": ANTIGO}, **vals))

    def _trocar(self, celular=NOVO, parceiro=None):
        """A troca de contato confirmada (com a prova: o núcleo aplica na hora)."""
        return (parceiro or self.titular)._gz_atualizar_contato(
            celular=celular, autor=self.admin, unidade=self.unidade, como="presente",
            documento_conferido=True, prova=_prova(celular=celular))

    def _mandar(self, pedido, chave):
        """Uma mensagem do pedido ("devolvido", que vale enquanto o pedido está aberto), já."""
        envio = pedido._gz_avisar("devolvido", chave=chave, contexto={"motivo": "confira a UC."},
                                  imediato=True, manual=True)
        envio._gz_enviar()
        return envio

    def _corpos(self, registro):
        registro.invalidate_recordset(["message_ids"])
        return " ".join(registro.message_ids.mapped("body"))


@tagged("post_install", "-at_install", "gz_0811_n2b")
class TestContatoAdesao(_Contato, GzClinicaTestCase):

    # ── item 10 (SEG-2): a troca derruba as credenciais do pedido ──────
    def test_troca_derruba_as_credenciais_do_pedido(self):
        """Com o código, o acesso da página, os links pessoais, de documentos e de retomada, a
        sessão de assinatura e o convite abertos, a troca de contato derruba TODOS; o pedido
        passa ao celular novo. Falha se um campo for esquecido (um subTest por credencial)."""
        pedido = self._pedido()
        agora = fields.Datetime.now()
        pedido.write({"codigo_hash": pedido._gz_hash("edicao:123456"),
                      "codigo_expira": agora + timedelta(minutes=10), "codigo_tentativas": 0,
                      "edicao_codigo_pendente": True})
        acesso = pedido._gz_abrir_para_editar()
        pessoal = pedido._gz_link_acompanhar().rsplit("/", 1)[1]
        documentos = pedido._gz_link_documentos(["foto_conta"]).rsplit("/", 1)[1]
        pedido._gz_link_retomada()
        segredo = pedido._gz_autenticar_navegador(NAVEGADOR)
        Convite = self.env["gz.clinica.adesao.convite"]
        convite = Convite._gz_criar(self.vinculo, adesao=pedido)[1].rsplit("/", 1)[1]
        abertos = {
            "código do pedido": lambda: bool(pedido.edicao_codigo_pendente and pedido.codigo_hash),
            "acesso da página": lambda: pedido._gz_acesso_ok(acesso),
            "link pessoal": lambda: pedido._gz_acompanhar_ok(pessoal),
            "link de documentos": lambda: pedido._gz_docs_token_ok(documentos),
            "link de retomada": lambda: bool(pedido.retomada_hash),
            "sessão de assinatura": lambda: pedido._gz_autenticacao_valida(segredo, NAVEGADOR),
            "convite": lambda: bool(Convite._gz_achar(convite)),
        }
        for nome, vale in abertos.items():
            self.assertTrue(vale(), "o cenário abre %s" % nome)
        troca = self._trocar()
        self.env.invalidate_all()
        for nome, vale in abertos.items():
            with self.subTest(credencial=nome):
                self.assertFalse(vale(), "%s caiu com a troca" % nome)
        self.assertEqual(pedido.celular, NOVO, "o pedido segue o celular novo")
        self.assertIn("links pessoais", troca.revogados or "")
        self.assertIn(NOVO[-9:], _digitos(pedido._gz_destino_whatsapp()))

    # ── BUG-12: o pedido de titular ativo segue o contato do cadastro ──
    def test_pedido_de_titular_ativo_manda_ao_contato_do_cadastro(self):
        """O cadastro mudou depois que o pedido nasceu (o pedido guardou o número de então): as
        mensagens vão ao celular ATUAL do cadastro. Base: iam ao número velho do pedido."""
        pedido = self._pedido()
        contato_de_teste(self.titular, phone="+55 48 97777-1212")
        self.assertEqual(_digitos(pedido._gz_destino_whatsapp()), "5548977771212")
        self._mandar(pedido, "bug12")
        self.assertEqual(_digitos(self.enviados[-1][0]), "5548977771212")
        # re-revisão (CD-2): a linha do chatter do pedido não leva dígito do número
        self.assertIn("— enviado.", self._corpos(pedido))
        self.assertNotIn("celular final", self._corpos(pedido))

    # ── item 13 (BUG-04): número errado ───────────────────────────────
    def test_numero_errado_nada_sai_para_ele_ate_o_contato_mudar(self):
        """"Número errado": os links que foram a ele caem, a fila descarta com o motivo, o código
        não sai; outra pessoa com o MESMO número continua recebendo (o bloqueio é da pessoa);
        trocado o contato, as mensagens voltam (ao número novo)."""
        pedido = self._pedido()
        pessoal = pedido._gz_link_acompanhar().rsplit("/", 1)[1]
        pedido._gz_marcar_numero_errado(self.admin)
        self.assertTrue(pedido._gz_numero_bloqueado())
        self.assertFalse(pedido._gz_destino_whatsapp())
        self.assertFalse(pedido._gz_acompanhar_ok(pessoal), "o link que foi ao estranho caiu")
        envio = self._mandar(pedido, "item13")
        self.assertEqual(envio.estado, "cancelado")
        self.assertIn("número marcado como errado", envio.erro)
        self.assertFalse(self.enviados, "nada saiu para o número errado")
        with self.assertRaisesRegex(UserError, "Não conseguimos enviar o código"):
            pedido._gz_enviar_codigo_edicao()
        self.assertFalse(self.enviados)
        self.assertIn("Número marcado como errado em", pedido._gz_numero_errado_texto())
        # outra titular com o mesmo celular (família) recebe normalmente
        outra, outro_vinculo = self._cenario(self.env, cpf=cpf_de_teste("Outra Titular N2b"),
                                             sufixo=" N2b")
        pedido_b = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": outra.id, "titular_vinculo_id": outro_vinculo.id,
            "convenio_id": outro_vinculo.convenio_id.id, "cpf": _digitos(outra.vat),
            "company_id": outro_vinculo.convenio_id.convenio_company_id.id,
            "tipo": "inclusao", "estado": "aguardando_assinatura", "celular": ANTIGO})
        self.assertEqual(self._mandar(pedido_b, "item13b").estado, "enviado")
        # o contato trocado solta sozinho: a mensagem vai ao número novo
        self.enviados.clear()
        self._trocar()
        self.assertFalse(pedido._gz_numero_bloqueado())
        self.assertEqual(self._mandar(pedido, "item13c").estado, "enviado")
        self.assertEqual(_digitos(self.enviados[-1][0])[-9:], NOVO[-9:])

    # ── BUG-08: falecimento informado ─────────────────────────────────
    def test_falecido_nao_recebe_fila_codigo_nem_convite(self):
        """Com o falecimento informado (mensagens suspensas), nada da adesão sai para a pessoa:
        a fila descarta, o código não sai, o convite da ficha recusa. Base: tudo saía."""
        pedido = self._pedido()
        self.titular._gz_registrar_falecimento(self.unidade._gz_hoje(), self.admin, self.unidade)
        envio = self._mandar(pedido, "falecido")
        self.assertEqual(envio.estado, "cancelado")
        self.assertIn("suspensas", envio.erro)
        with self.assertRaisesRegex(UserError, "Não conseguimos enviar o código"):
            pedido._gz_enviar_codigo_edicao()
        with self.assertRaisesRegex(UserError, "suspensas"):
            self.titular.action_gz_enviar_link_inclusao()
        protocolo = self.env["gz.clinica.adesao"]._gz_avisar(
            "protocolo_gestor", chave="protocolo_gestor:falecido", pessoa=self.titular,
            empresa=self.unidade, imediato=True, manual=True,
            contexto={"protocolo": "GES/2026/00001", "assunto": "cobranca",
                      "resposta_ate": "2026-11-11"})
        protocolo._gz_enviar()
        self.assertEqual(protocolo.estado, "cancelado")
        self.assertFalse(self.enviados, "nada saiu para quem faleceu")

    # ── item 12 (ENG-CONTATO-4): a aprovação pelo método único ────────
    def test_aprovacao_com_prova_troca_pelo_metodo_e_avisa_o_antigo(self):
        """O celular provado SÓ por código no WhatsApp do pedido entra no cadastro pela troca do
        núcleo (`como="aprovacao"`): o registro, o aviso ao celular antigo (sem nome nem o número
        novo) e nenhuma nota com o número antigo inteiro. Base: gravava direto (a trava recusa)."""
        pedido = self._pedido(estado="pendente", celular=NOVO, celular_confirmado_wa=True)
        self.assertTrue(pedido._gz_prova_do_celular())
        self.assertTrue(pedido._gz_celular_na_aprovacao())
        troca = self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", self.titular.id)])
        self.assertEqual((troca.estado, troca.como), ("confirmada", "aprovacao"))
        self.assertIn(NOVO[-9:], _digitos(self.titular.phone))
        [(fone, texto)] = self.diretos
        self.assertEqual(_digitos(fone)[-9:], ANTIGO[-9:], "o aviso vai ao celular antigo")
        self.assertNotIn("Marina", texto)
        self.assertNotIn(NOVO[-4:], _digitos(texto))
        self.assertNotIn("99988-7766", self._corpos(self.titular))

    def test_aprovacao_sem_prova_nao_muda_o_cadastro(self):
        """Sem prova — o código também foi ao e-mail (podia ter sido lido lá), ou o e-mail do
        pedido nunca recebeu código — o cadastro não muda: a aprovação segue com o alerta "use
        Atualizar contato". Base: gravava o celular e o e-mail não provados."""
        contato_de_teste(self.titular, email=False)
        pedido = self._pedido(estado="pendente", celular=NOVO, celular_confirmado_wa=True,
                              email_codigo="marina@exemplo.com", t_email="outra@exemplo.com",
                              codigo_email_ok=True)
        self.assertFalse(pedido._gz_prova_do_celular())
        self.assertFalse(pedido._gz_prova_do_email())
        self.assertFalse(pedido._gz_celular_na_aprovacao())
        self.assertEqual(_digitos(self.titular.phone)[-9:], ANTIGO[-9:])
        self.assertFalse(self.titular.email)
        self.assertIn("Atualizar contato", pedido.alertas)
        self.assertFalse(self.env["gz.clinica.contato.troca"].sudo().search_count(
            [("partner_id", "=", self.titular.id)]))
        # o e-mail que recebeu e confirmou o código entra (e só onde o cadastro não tinha)
        pedido.write({"t_email": "marina@exemplo.com", "celular": ANTIGO})
        self.assertTrue(pedido._gz_prova_do_email())
        self.assertTrue(pedido._gz_celular_na_aprovacao())
        self.assertEqual(self.titular.email, "marina@exemplo.com")

    # ── "Troca de celular confirmada" pelo método único ──────────────
    def test_troca_de_celular_confirmada_pelo_metodo(self):
        """C1-1: o botão passa pela troca do núcleo (`como="presente"`, documento conferido, a
        prova do pedido); a nota mantém o prefixo e não leva o número antigo. Sem prova (o
        WhatsApp não levou o código), recusa: "Atualizar contato". Base: gravava direto."""
        pedido = self._pedido(celular=NOVO, troca_celular=True, celular_confirmado_wa=True)
        self.assertTrue(pedido._gz_troca_a_confirmar())
        semprova = self._pedido(celular="48977776666", troca_celular=True,
                                celular_nao_confirmado=True)
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            semprova.action_gz_confirmar_troca()
        pedido.action_gz_confirmar_troca()
        self.env.invalidate_all()
        troca = self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", self.titular.id)])
        self.assertEqual((troca.estado, troca.como), ("confirmada", "presente"))
        self.assertTrue(troca.documento_conferido)
        self.assertIn(NOVO[-9:], _digitos(self.titular.phone))
        self.assertTrue(pedido.troca_confirmada_em)
        corpos = self._corpos(self.titular)
        self.assertIn("Troca de celular confirmada com o titular por", corpos)
        self.assertNotIn("99988-7766", corpos, "o número antigo inteiro não vai à nota")

    # ── Q3 (ENG §2.9; SEG-3): o celular digitado ──────────────────────
    def test_q3_compartilhado_com_aviso_e_da_equipe_recusado(self):
        """O celular de outro paciente segue, com o aviso só para a conferência; o de alguém da
        equipe é recusado — no site com a frase que não diz de quem é, no balcão com o motivo."""
        equipe = new_test_user(self.env, login="n2b_equipe", groups="base.group_user")
        equipe.partner_id.phone = "+55 48 99555-1234"
        self.env["res.partner"].create({"name": "Ana Clara Souza", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "phone": "+55 48 99666-4321"})
        pedido = self.env["gz.clinica.adesao"].sudo().create({
            "cpf": _digitos(CPF_NOVO), "convenio_id": self.coop.id,
            "company_id": self.unidade.id, "tipo": "cadastro"})
        with self.assertRaisesRegex(UserError, "não pode ser usado neste pedido"):
            pedido._gz_conferir_celular_digitado("48995551234")
        with self.assertRaisesRegex(UserError, "equipe"):
            pedido._gz_conferir_celular_digitado("48995551234", publico=False)
        aviso = pedido._gz_conferir_celular_digitado("48996664321")
        self.assertIn("Ana", aviso)
        self.assertIn(aviso, pedido.alertas)
        balcao = self.env["gz.clinica.adesao"]._gz_pedido_novo(
            cpf_de_teste("Pedido do Balcao N2b"), self.coop, self.unidade, identificada=True,
            celular="48995551234")
        self.assertIn("equipe", balcao["erro"])
        self.assertFalse(balcao["adesao"])

    # ── o contato nascido no pedido é dado do pedido ──────────────────
    def _pendente(self, nome="Carlos Pendente"):
        """O contato do pré-cadastro como o pedido o cria (pelo caminho do servidor), o vínculo
        inativo esperando a aprovação e o pedido aberto que o criou (`titular_criado`)."""
        pendente = self.env["res.partner"].with_context(
            gz_adesao_cadastro_pendente=marca_do_servidor()).create({
                "name": nome, "is_paciente": False, "gz_cadastro_pendente": True,
                "phone": "+55 48 99123-4567"})
        self.env["gz.clinica.paciente.convenio"].with_context(
            gz_transferencia=marca_do_servidor()).create({
                "paciente_id": pendente.id, "convenio_id": self.coop.id,
                "tipo_titularidade": "titular", "numero_identificacao": "UC-N2B-9",
                "ativo": False, "aguardando_aprovacao": True})
        pedido = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "estado": "aguardando_assinatura", "titular_id": pendente.id,
            "titular_criado": True, "cpf": _digitos(CPF_NOVO), "convenio_id": self.coop.id,
            "company_id": self.unidade.id})
        return pendente, pedido

    def test_contato_do_cadastro_pendente_nao_e_protegido(self):
        """O contato criado pelo pré-cadastro não é protegido enquanto o pedido que o criou está
        aberto (e ele não é titular ativo): a correção do pedido o acompanha. O pedido encerrado,
        protegido. A titular de verdade, sempre."""
        pendente, pedido = self._pendente()
        self.assertFalse(pendente._gz_contato_protegido())
        pendente.write({"phone": "+55 48 99123-0000"})
        pedido.write({"estado": "cancelada"})
        self.assertTrue(pendente._gz_contato_protegido(), "sem o pedido aberto, protegido")
        self.assertTrue(self.titular._gz_contato_protegido())

    def test_marca_pendente_e_do_servidor_e_nao_tira_a_protecao_do_titular(self):
        """Revisão (Importante 1): a marca `gz_cadastro_pendente` gravada por fora (RPC,
        importação, MCP) é recusada — também em `sudo`; e, mesmo ligada (pelo servidor) num
        titular ATIVO, ele continua protegido: o celular não muda sem a troca. Base: a marca
        sozinha tirava a proteção e o celular mudava direto."""
        for quem, parceiro in (("administrador", self.titular.with_user(self.admin)),
                               ("sudo", self.titular.sudo())):
            with self.subTest(quem=quem), self.assertRaises(AccessError):
                parceiro.write({"gz_cadastro_pendente": True})
        with self.assertRaises(AccessError):
            self.env["res.partner"].sudo().create({"name": "Forjado N2b",
                                                   "gz_cadastro_pendente": True})
        # re-revisão (Menor 4): também pelo padrão do contexto (o `create` o aplica depois)
        with self.assertRaises(AccessError):
            self.env["res.partner"].sudo().with_context(default_gz_cadastro_pendente=True).create(
                {"name": "Forjado N2b pelo padrão"})
        self.titular.with_context(gz_adesao_cadastro_pendente=marca_do_servidor()).write(
            {"gz_cadastro_pendente": True})
        self.assertTrue(self.titular.gz_cadastro_pendente)
        self.assertTrue(self.titular._gz_contato_protegido())
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            self.titular.sudo().write({"phone": "+55 48 99123-0000"})

    # ── BUG-12 com fixo no cadastro (revisão: Importante 2 e Menor 6) ──
    def test_bug12_com_fixo_no_cadastro_vale_o_celular_do_pedido(self):
        """Titular ativo com FIXO no cadastro e o celular digitado no pedido (o balcão aceita o
        digitado quando o cadastro não tem celular): as mensagens, o código do pedido e o de
        alterar vão ao celular do pedido — os três ao MESMO número. Base: as mensagens iam ao
        fixo (e falhavam por "sem WhatsApp")."""
        contato_de_teste(self.titular, phone="(48) 3434-5566")
        pedido = self._pedido(celular=NOVO)
        for nome, numero in (("mensagens", pedido._gz_destino_whatsapp()),
                             ("código do pedido", pedido._gz_celular_destino()),
                             ("código de alterar", pedido._gz_celular_do_pedido())):
            with self.subTest(destino=nome):
                self.assertEqual(_digitos(numero)[-11:], NOVO)
        self._mandar(pedido, "fixo")
        self.assertEqual(_digitos(self.enviados[-1][0])[-11:], NOVO)

    # ── Importante 3: a troca na espera de 7 dias do termo de alto impacto ──
    def test_troca_na_espera_nao_reenvia_termo_de_alto_impacto(self):
        """Pedido com o termo de CANCELAMENTO esperando a assinatura: na troca de contato, a
        espera de 7 dias vale para ele (a regra da ponte, `_gz_termo_bloqueio_envio`) — nenhum
        "assinar" ao contato recém-trocado, o que esperava na fila com o link do pedido é
        descartado e a equipe recebe a nota. Base: o "assinar" saía ao contato novo (no golpe, o
        do golpista). V4 (BUG-03 do conselho V3): a espera ficou só no cancelamento (dinheiro);
        a troca de UC não espera mais — por isso o teste usa o termo de cancelamento."""
        pedido = self._pedido()
        termo = self.env["gz.contrato"].sudo().create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_cancelamento").id,
            "company_id": self.unidade.id, "vinculo_id": self.vinculo.id,
            "parte_ids": [(0, 0, {"papel": "contratante", "partner_id": self.titular.id,
                                  "nome": self.titular.name})]})
        termo.with_context(gz_contrato_interno=True).write({"estado": "em_assinatura"})
        pedido.write({"termo_ids": [(4, termo.id)]})
        self.assertEqual(termo._gz_acao_alto_impacto(), "cancelar")
        antes = pedido._gz_avisar("assinar", chave="assinar:antes", manual=True)
        self.assertEqual(antes.estado, "pendente")
        troca = self._trocar()
        assinar = pedido.envio_ids.filtered(lambda e: e.momento == "assinar")
        self.assertEqual(assinar, antes, "nenhum assinar novo")
        self.assertEqual(antes.estado, "cancelado", "o que esperava na fila não sai")
        self.assertIn("não foi reenviado", self._corpos(pedido))
        self.assertIn("sem reenvio do termo por segurança", troca.revogados or "")

    # ── Item 6 da correção: a aprovação abre a espera e não convida ninguém ──
    def test_aprovacao_com_troca_nao_convida_para_o_portal(self):
        """A troca por `aprovacao` abre a espera de 7 dias, em que o núcleo recusa o convite do
        portal (`_action_reset_password`, "Dar acesso"). O fluxo da aprovação não cria usuário
        nem manda convite — a aprovação conclui. Se um dia mandar, este teste avisa (o convite
        teria de ser adiado, com a nota "convite do portal a partir de dd/mm")."""
        Convite = self.env["gz.clinica.adesao.convite"]
        convite, _link = Convite._gz_criar(self.vinculo)
        pedido, _acesso = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        with patch("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo."
                   "_gz_termo_enviar_agora", return_value=None):
            pedido._gz_incluir([{"nome": "Lia Souza Lima", "data_nascimento": "2015-03-03",
                                 "parentesco": "filho", "sexo": "F", "cpf": False,
                                 "telefone": False, "email": False, "foto": False}])
        pedido.sudo().write({"estado": "pendente", "contrato_id": False, "celular": NOVO,
                             "celular_confirmado_wa": True, "email_codigo": False})
        simular_termo_assinado(pedido)   # Q59: aprova com o termo assinado
        convites = []
        Usuario = type(self.env["res.users"])
        Assistente = type(self.env["portal.wizard.user"])
        with patch.object(Usuario, "_action_reset_password",
                          side_effect=lambda *a, **k: convites.append("senha")), \
                patch.object(Assistente, "action_grant_access",
                             side_effect=lambda *a, **k: convites.append("acesso")):
            pedido.action_aprovar()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(self.titular._gz_contato_carencia_ate(), "a troca abriu a espera")
        self.assertIn(NOVO[-9:], _digitos(self.titular.phone))
        self.assertEqual(convites, [], "a aprovação não convida para o portal")

    # ── Menores 1, 7, 8, 9 e 10 da revisão ─────────────────────────────
    def test_desfazer_numero_errado_por_quem_nao_e_administrador(self):
        """Menor 1: o "Desfazer" pela recepção (sem ser administradora; o campo é do servidor) e
        com a mesma marca em pedido de OUTRA unidade: o número continua errado para a pessoa até
        o último pedido desfazer. Base: `AccessError` (busca fora de `sudo`)."""
        outra = self.env["res.company"].create({"name": "Outra Unidade N2b"})
        aqui, la = self._pedido(), self._pedido(company_id=outra.id)
        aqui._gz_marcar_numero_errado(self.admin)
        la._gz_marcar_numero_errado(self.admin)
        recepcao = new_test_user(self.env, login="n2b_desfazer", groups="gz_clinica.group_recepcao",
                                 company_id=self.unidade.id,
                                 company_ids=[(6, 0, self.unidade.ids)])
        self.assertTrue(aqui.with_user(recepcao)._gz_desfazer_numero_errado(recepcao))
        self.assertTrue(self.titular._gz_adesao_numero_errado(), "o outro pedido ainda marca")
        la._gz_desfazer_numero_errado(self.admin)
        self.assertFalse(self.titular._gz_adesao_numero_errado())
        self.assertNotIn(ANTIGO[-4:], self._corpos(aqui), "a nota não leva dígito (Menor 4)")

    def test_numero_errado_derruba_o_convite_da_ficha(self):
        """Menor 9: o convite da ficha (sem pedido) foi ao celular do cadastro; marcado esse
        número como errado, o convite deixa de valer. Base: continuava valendo."""
        Convite = self.env["gz.clinica.adesao.convite"]
        token = Convite._gz_criar(self.vinculo, origem="ficha")[1].rsplit("/", 1)[1]
        self.assertTrue(Convite._gz_achar(token))
        self._pedido()._gz_marcar_numero_errado(self.admin)
        self.assertFalse(Convite._gz_achar(token))

    def test_convite_da_ficha_sem_pedido_cai_na_troca(self):
        """Menor 8: o convite da ficha, sem pedido, expira na troca de contato (foi ao contato
        antigo)."""
        Convite = self.env["gz.clinica.adesao.convite"]
        token = Convite._gz_criar(self.vinculo, origem="ficha")[1].rsplit("/", 1)[1]
        troca = self._trocar()
        self.assertFalse(Convite._gz_achar(token))
        self.assertIn("convite de inclusão de dependentes", troca.revogados or "")

    def test_numero_errado_sai_quando_a_troca_confirma_esse_numero(self):
        """Menor 8: o celular novo do pedido (troca de celular a confirmar) foi marcado como
        errado; depois a pessoa prova no balcão que o número É dela ("Atualizar contato"): a
        marca sai e as mensagens voltam a ele."""
        pedido = self._pedido(celular=NOVO, troca_celular=True, celular_confirmado_wa=True)
        self.assertEqual(_digitos(pedido._gz_destino_whatsapp())[-11:], NOVO)
        pedido._gz_marcar_numero_errado(self.admin)
        self.assertTrue(pedido._gz_numero_bloqueado())
        self._trocar(celular=NOVO)
        self.assertFalse(pedido._gz_numero_bloqueado())
        self.assertFalse(self.titular._gz_adesao_numero_errado())
        self.assertFalse(pedido.sudo().numero_errado_chave)

    def test_mesma_chave_para_duas_pessoas(self):
        """Menor 7: a mesma chave do fato para duas pessoas (sem pedido) são duas mensagens — a
        segunda não devolve calada a da primeira. Base: devolvia o envio da outra pessoa."""
        outra, _vinculo = self._cenario(self.env, cpf=cpf_de_teste("Outra Pessoa N2b"),
                                        sufixo=" Chave N2b")
        contexto = {"protocolo": "GES/2026/00077", "assunto": "multa",
                    "resposta_ate": "2026-11-11"}
        Adesao = self.env["gz.clinica.adesao"]
        um = Adesao._gz_avisar("protocolo_gestor", chave="protocolo_gestor:GES/2026/00077",
                               pessoa=self.titular, empresa=self.unidade, contexto=contexto)
        dois = Adesao._gz_avisar("protocolo_gestor", chave="protocolo_gestor:GES/2026/00077",
                                 pessoa=outra, empresa=self.unidade, contexto=contexto)
        self.assertNotEqual(um, dois)
        self.assertEqual((um.partner_id, dois.partner_id), (self.titular, outra))
        self.assertEqual(Adesao._gz_avisar(
            "protocolo_gestor", chave="protocolo_gestor:GES/2026/00077", pessoa=outra,
            empresa=self.unidade, contexto=contexto), dois, "a mesma pessoa: o mesmo envio")

    def test_o7_recusa_quando_o_titular_ja_assinou_e_falta_a_empresa(self):
        """Menor 10: com a empresa também assinando (`empresa_assina`), o titular já assinou e o
        termo segue "em assinatura": a correção do contato recusa como depois de assinado. Base:
        a correção refazia um termo que o titular já tinha assinado."""
        pedido = self._pedido(tipo="cadastro")
        termo = self.env["gz.contrato"].sudo().create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
            "company_id": self.unidade.id, "vinculo_id": self.vinculo.id})
        assinatura = self.env["gz.sign.request"].sudo().create({
            "documento": base64.b64encode(b"%PDF-1.4 N2b"), "documento_nome": "termo.pdf",
            "company_id": self.unidade.id, "res_model": "gz.contrato", "res_id": termo.id,
            "state": "enviado"})
        self.env["gz.sign.signer"].sudo().create([
            {"request_id": assinatura.id, "nome": self.titular.name,
             "partner_id": self.titular.id, "state": "assinado"},
            {"request_id": assinatura.id, "nome": self.unidade.name,
             "partner_id": self.unidade.partner_id.id, "state": "pendente"}])
        termo.with_context(gz_contrato_interno=True).write(
            {"estado": "em_assinatura", "request_id": assinatura.id})
        pedido.write({"contrato_id": termo.id})
        with self.assertRaisesRegex(UserError, "Depois de assinado"):
            pedido._gz_contato_da_correcao({}, NOVO, self.admin)
        # re-revisão (Menor 5): na ordem paralela, quem assinou antes foi o REPRESENTANTE da
        # empresa (não o contato dela) — o titular (o contratante) ainda não: a correção segue
        outro = self._pedido(tipo="cadastro")
        termo2 = self.env["gz.contrato"].sudo().create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
            "company_id": self.unidade.id, "vinculo_id": self.vinculo.id})
        assinatura2 = self.env["gz.sign.request"].sudo().create({
            "documento": base64.b64encode(b"%PDF-1.4 N2b 2"), "documento_nome": "termo.pdf",
            "company_id": self.unidade.id, "res_model": "gz.contrato", "res_id": termo2.id,
            "state": "enviado"})
        representante = self.env["res.partner"].create({"name": "Representante N2b"})
        self.env["gz.sign.signer"].sudo().create([
            {"request_id": assinatura2.id, "nome": representante.name,
             "partner_id": representante.id, "state": "assinado"},
            {"request_id": assinatura2.id, "nome": self.titular.name,
             "partner_id": self.titular.id, "state": "pendente"}])
        termo2.with_context(gz_contrato_interno=True).write(
            {"estado": "em_assinatura", "request_id": assinatura2.id})
        outro.write({"contrato_id": termo2.id})
        self.assertEqual(outro._gz_contato_da_correcao({}, NOVO, self.admin), {"celular": NOVO})

    # ── re-revisão (rodada 2) ─────────────────────────────────────────
    def _usuario_portal(self, pessoa, email):
        """O usuário do portal do paciente, ligado ao contato dele (o login é o e-mail)."""
        contato_de_teste(pessoa, email=email)
        return self.env["res.users"].with_context(no_reset_password=True).create({
            "login": email, "partner_id": pessoa.id,
            "group_ids": [Command.set([self.env.ref("base.group_portal").id])]})

    def test_editar_da_area_aceita_o_email_do_proprio_titular_com_portal(self):
        """Importante 1: o "Editar contrato" da área valida num registro em memória
        (`Adesao.new(...)._gz_validar_titular(entrada)`) com o e-mail ATUAL do titular — que tem
        usuário do portal: aceito. Com `pessoa` (o titular), o e-mail que muda para o de alguém da
        equipe é recusado com o MOTIVO (canal da equipe), e o dele mesmo passa. Base: recusava o
        próprio e-mail do titular, com a frase do público."""
        self._usuario_portal(self.titular, "marina.portal@exemplo.com")
        equipe = new_test_user(self.env, login="n2b.editar.equipe@convsul.test",
                               groups="base.group_user")
        entrada = dict(DADOS_TITULAR, email="marina.portal@exemplo.com")
        modelo = self.env["gz.clinica.adesao"].new({
            "company_id": self.unidade.id, "tipo": "cadastro", "convenio_id": self.coop.id})
        vals = modelo._gz_validar_titular(entrada, documentos_depois=True)
        self.assertEqual(vals["t_email"], "marina.portal@exemplo.com")
        # re-revisão 2 (achado 1): a assinatura que a área chama no Editar — com a pessoa e o
        # canal da equipe: o próprio e-mail passa, o de alguém da equipe é recusado com o motivo
        modelo._gz_validar_titular(entrada, documentos_depois=True, pessoa=self.titular,
                                   canal=CANAL_EQUIPE)
        with self.assertRaisesRegex(UserError, "e-mail é de um usuário do sistema"):
            modelo._gz_validar_titular(dict(entrada, email=equipe.login), documentos_depois=True,
                                       pessoa=self.titular, canal=CANAL_EQUIPE)
        # sem o canal, o padrão é a página (a frase neutra: falha para o lado fechado)
        with self.assertRaisesRegex(UserError, "não pode ser usado neste pedido"):
            modelo._gz_validar_titular(dict(entrada, email=equipe.login), documentos_depois=True,
                                       pessoa=self.titular)

    def test_a1_email_do_cadastro_existente_vale_depois_do_envio(self):
        """Importante 1 (A1): o CPF já tinha cadastro (com usuário do portal) e o pedido foi feito
        com outro celular — depois do envio a pessoa do vínculo é o contato pendente, mas o e-mail
        dela (do cadastro que já existia) continua aceito nas correções. Base: recusado em toda
        correção depois do envio."""
        beatriz = self.env["res.partner"].create({"name": "Beatriz Cadastro N2b",
                                                  "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO})
        self._usuario_portal(beatriz, "beatriz.portal@exemplo.com")
        _pendente, pedido = self._pendente("Beatriz Pendente N2b")
        vinculo = self.env["gz.clinica.paciente.convenio"].search(
            [("paciente_id", "=", pedido.titular_id.id)], limit=1)
        pedido.write({"cadastro_existente_id": beatriz.id, "titular_vinculo_id": vinculo.id})
        dados = dict(DADOS_TITULAR, email="beatriz.portal@exemplo.com")
        self.assertEqual(pedido._gz_validar_titular(dados, documentos_depois=True)["t_email"],
                         "beatriz.portal@exemplo.com")
        self.assertTrue(pedido._gz_conferir_email_digitado("Beatriz.Portal@exemplo.com"))

    def test_email_de_usuario_pela_regra_do_nucleo(self):
        """Out-of-scope da re-revisão: o destino do código por e-mail (`_gz_email_de_usuario`)
        usa a regra do núcleo — usuário INATIVO conta; "_" do e-mail não é curinga. Base: só os
        ativos e `=ilike`."""
        equipe = new_test_user(self.env, login="joaoxsilva.n2b@convsul.test",
                               groups="base.group_user")
        pedido = self._pedido()
        self.assertFalse(pedido._gz_email_de_usuario("joao_silva.n2b@convsul.test"),
                         "o '_' digitado não é curinga")
        self.assertTrue(pedido._gz_email_de_usuario("JOAOXSILVA.n2b@convsul.test"))
        equipe.active = False
        self.assertTrue(pedido._gz_email_de_usuario("joaoxsilva.n2b@convsul.test"),
                        "inativo também conta")

    def test_troca_nao_deixa_o_contato_anterior_no_historico_do_lead(self):
        """Out-of-scope da re-revisão (o CRM): o lead ligado à titular copia o e-mail e o
        telefone dela (campos rastreados e calculados); na troca, o lead fica com o contato novo
        SEM a linha "anterior → novo" no histórico (CD-2). Base: o recálculo gravava a linha."""
        contato_de_teste(self.titular, email="marina@antigo.test")
        lead = self.env["crm.lead"].create({"name": "Lead da Marina N2b",
                                            "partner_id": self.titular.id})
        self.assertEqual(lead.email_from, "marina@antigo.test")
        self.env.flush_all()
        self.env.cr.flush()
        antes = lead.message_ids.tracking_value_ids
        self.titular._gz_atualizar_contato(
            celular=NOVO, email="marina@novo.test", autor=self.admin, unidade=self.unidade,
            como="presente", documento_conferido=True,
            prova=_prova(celular=NOVO, email="marina@novo.test"))
        self.env.flush_all()
        self.env.cr.flush()
        lead.invalidate_recordset()
        self.assertEqual(lead.email_from, "marina@novo.test")
        self.assertIn(NOVO[-9:], _digitos(lead.phone))
        novos = lead.message_ids.tracking_value_ids - antes
        self.assertFalse(novos.filtered(lambda t: t.field_id.name in ("email_from", "phone")),
                         novos.mapped(lambda t: (t.field_id.name, t.old_value_char)))
        historico = " ".join(lead.message_ids.mapped(lambda m: str(m.body or "")))
        self.assertNotIn("antigo.test", historico)

    def test_juntar_contato_de_pre_cadastro_aberto_recusa_com_o_motivo(self):
        """Re-revisão (Menor 4): o "Juntar contatos" com o contato de um pré-cadastro aberto
        recusa com o motivo (o pedido depende dele até a aprovação)."""
        pendente, pedido = self._pendente("Carla Juntar N2b")
        outro = self.env["res.partner"].create({"name": "Carla Juntar N2b"})
        assistente = self.env["base.partner.merge.automatic.wizard"].create({})
        with self.assertRaisesRegex(UserError, r"pré-cadastro do autoatendimento \(%s\)"
                                    % re.escape(pedido.name)):
            assistente._merge((pendente | outro).ids, outro, extra_checks=False)

    def test_token_da_copia_fora_do_log_e_da_fila(self):
        """Importante 2: o caminho da cópia está no `log_tokens` (o token sai do log de
        requisição) e na guarda do contexto da fila (`_LINK_DE_ACESSO`)."""
        self.assertIn("/adesao/copia/", log_tokens.prefixos())
        token = "AbCdEf0123456789_-AbCdEf0123456789_-abcd"
        linha = log_tokens.mascarar('"GET /adesao/copia/%s HTTP/1.1" 200 -' % token)
        self.assertNotIn(token, linha)
        self.assertIn("/adesao/copia/***", linha)
        with self.assertRaises(ValueError):
            self._pedido()._gz_avisar("devolvido", chave="copia:no:contexto",
                                      contexto={"motivo": "https://x/adesao/copia/%s" % token})

    # ── O7 (dono, 08/11 22:22): as regras da correção do contato ──────
    def test_o7_correcao_do_contato_recusa_inclusao_e_assinado(self):
        """A correção do contato pela recepção: no pedido de inclusão (o contato é o do cadastro
        de quem já é titular), só pelo "Atualizar contato"; com termo assinado, a frase do dono;
        celular da equipe, recusado. Base: o parâmetro não existia (o celular nunca mudava)."""
        inclusao = self._pedido()
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            inclusao._gz_contato_da_correcao({}, NOVO, self.admin)
        self.assertEqual(inclusao._gz_contato_da_correcao({}, ANTIGO, self.admin), {},
                         "o mesmo número não é mudança")
        cadastro = self._pedido(tipo="cadastro")
        self.assertEqual(cadastro._gz_contato_da_correcao({}, NOVO, self.admin),
                         {"celular": NOVO})
        equipe = new_test_user(self.env, login="n2b_equipe_o7", groups="base.group_user")
        equipe.partner_id.phone = "+55 48 99555-1234"
        with self.assertRaisesRegex(UserError, "equipe"):
            cadastro._gz_contato_da_correcao({}, "48995551234", self.admin)
        with self.assertRaisesRegex(UserError, "e-mail é de um usuário do sistema"):
            cadastro._gz_contato_da_correcao({"t_email": equipe.login}, None, self.admin)
        # Menor 5: a regra do núcleo conta também o usuário INATIVO (SEG-3)
        inativo = new_test_user(self.env, login="n2b.inativo@convsul.test",
                                groups="base.group_user")
        inativo.active = False
        with self.assertRaisesRegex(UserError, "e-mail é de um usuário do sistema"):
            cadastro._gz_contato_da_correcao({"t_email": "N2B.Inativo@convsul.test"}, None,
                                             self.admin)
        with self.assertRaises(ValueError):
            cadastro._gz_contato_da_correcao({}, NOVO, None)    # o celular, só a recepção

    # ── os momentos à pessoa (PRD §5-A3, A5) ──────────────────────────
    def test_protocolo_ao_contato_do_cadastro_sem_pedido(self):
        """`protocolo_gestor` à PESSOA, sem pedido: ao celular do cadastro, com o número, o
        assunto e a data da resposta por extenso; nunca CPF nem UC. Falecimento e separação não
        mandam protocolo (erro de quem chama). Base: o momento não existia."""
        envio = self.env["gz.clinica.adesao"]._gz_avisar(
            "protocolo_gestor", chave="protocolo_gestor:GES/2026/00012", pessoa=self.titular,
            empresa=self.unidade, imediato=True, manual=True,
            contexto={"protocolo": "GES/2026/00012", "assunto": "cobranca",
                      "resposta_ate": "2026-11-11"})
        self.assertFalse(envio.adesao_id)
        self.assertEqual(envio.partner_id, self.titular)
        self.assertTrue(envio._gz_enviar())
        fone, texto = self.enviados[-1]
        self.assertEqual(_digitos(fone)[-9:], ANTIGO[-9:])
        self.assertTrue(texto.startswith("Marina, registramos o seu pedido"), texto)
        for trecho in ("GES/2026/00012", "Assunto: cobrança", "quarta-feira, 11/11"):
            self.assertIn(trecho, texto)
        self.assertNotIn("52998224725", _digitos(texto))
        self.assertNotIn("UC-AUTO", texto)
        corpos = self._corpos(self.titular)
        self.assertIn("WhatsApp: Protocolo do registro para o gestor — enviado.", corpos)
        self.assertNotIn(ANTIGO[-4:], corpos, "sem dígito do número na nota (Menor 4)")
        for assunto in ("falecimento", "separacao"):
            with self.subTest(assunto=assunto), self.assertRaises(ValueError):
                self.env["gz.clinica.adesao"]._gz_avisar(
                    "protocolo_gestor", chave="p:%s" % assunto, pessoa=self.titular,
                    empresa=self.unidade, contexto={"protocolo": "GES/2026/00013",
                                                    "assunto": assunto,
                                                    "resposta_ate": "2026-11-11"})

    def test_segunda_via_so_de_termo_assinado_e_nunca_ao_numero_errado(self):
        """`segunda_via`: termo que não está assinado (aqui, que não existe) → descartada; celular
        do cadastro marcado como errado → descartada (a pessoa, não o pedido)."""
        envio = self.env["gz.clinica.adesao"]._gz_avisar(
            "segunda_via", chave="segunda_via:teste", pessoa=self.titular, empresa=self.unidade,
            imediato=True, manual=True, contexto={"contrato_id": 2 ** 31 - 1})
        envio._gz_enviar()
        self.assertEqual(envio.estado, "cancelado")
        self.assertIn("não está assinado", envio.erro)
        self._pedido()._gz_marcar_numero_errado(self.admin)
        protocolo = self.env["gz.clinica.adesao"]._gz_avisar(
            "protocolo_gestor", chave="protocolo_gestor:errado", pessoa=self.titular,
            empresa=self.unidade, imediato=True, manual=True,
            contexto={"protocolo": "GES/2026/00014", "assunto": "multa",
                      "resposta_ate": "2026-11-11"})
        protocolo._gz_enviar()
        self.assertEqual(protocolo.estado, "cancelado")
        self.assertIn("marcado como errado", protocolo.erro)
        self.assertFalse(self.enviados)


@tagged("post_install", "-at_install", "gz_0811_n2b")
class TestContatoAdesaoSite(_Assinatura, HttpCase):
    """Pelo site e com os termos REAIS (o gz_sign de verdade)."""

    def setUp(self):
        super().setUp()
        self.diretos = []
        direto = patch.object(type(self.env["gz.clinica.contato.troca"]), "_gz_whatsapp",
                              lambda _troca, fone, texto: self.diretos.append((fone, texto))
                              or {"ok": True, "motivo": ""})
        direto.start()
        self.addCleanup(direto.stop)

    def _corrigir(self, pedido, **argumentos):
        """O caminho de correção DESTE módulo (`edicao.py`, `_gz_salvar_edicao(..., celular=)`).
        A área (`gz_portal_recepcao/models/correcao.py`) sobrescreve o método com a lista de
        argumentos dela: até repassar o `celular` (como já repassa `sem_email_motivo`; lote
        R-SEG), a chamada pelo registro pararia lá — o teste chama a implementação da adesão."""
        return GzClinicaAdesaoEdicao._gz_salvar_edicao(pedido, [], **argumentos)

    def test_q3_site_responde_igual_e_recusa_o_celular_da_equipe(self):
        """Q3 no site: o celular de alguém da equipe é recusado com a frase neutra; o de outro
        paciente segue, com a MESMA resposta de um número livre (o nome de ninguém sai), e o
        aviso fica para a conferência. Base: o site aceitava calado o celular da equipe."""
        equipe = new_test_user(self.env, login="n2b_site_equipe", groups="base.group_user")
        equipe.partner_id.phone = "+55 48 99555-1234"
        self.env["res.partner"].create({"name": "Ana Clara Souza", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "phone": "+55 48 99666-4321"})
        r = self._rpc("/adesao/api/identificar", cpf=CPF_NOVO, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        recusa = self._rpc("/adesao/api/celular", email="titular.fw2@example.com",
                           celular="(48) 99555-1234")
        self.assertFalse(recusa["ok"])
        self.assertIn("não pode ser usado neste pedido", recusa["erro"])
        self.assertNotIn("equipe", recusa["erro"])
        compartilhado = self._rpc("/adesao/api/celular", email="titular.fw2@example.com",
                                  celular="(48) 99666-4321")
        self.assertTrue(compartilhado["ok"], compartilhado)
        self.assertNotIn("Ana", str(compartilhado))
        [pedido] = self._pedidos(CPF_NOVO)
        self.assertIn("Ana", pedido.alertas or "")

    def test_o7_recepcao_corrige_o_celular_antes_de_assinar(self):
        """O7: pré-cadastro esperando a assinatura; a recepção corrige o celular (sem código à
        parte): o contato nascido no pedido acompanha, o link pessoal antigo cai, o termo é
        refeito e vai ao celular novo, e NADA vai ao número anterior. Assinado, recusa. Base: o
        celular do pedido nunca mudava (o parâmetro não existia)."""
        self._ate_o_codigo(CPF_NOVO, celular="(48) 99666-0606")
        self._enviar_cadastro("Carlos Pereira Dias")
        [pedido] = self._pedidos(CPF_NOVO)
        self._em_assinatura(pedido)
        termo_antes = pedido.contrato_id
        pessoal = pedido._gz_link_acompanhar().rsplit("/", 1)[1]
        recepcao = new_test_user(self.env, login="n2b_recepcao", groups="base.group_user",
                                 company_id=self.unidade.id,
                                 company_ids=[(6, 0, self.unidade.ids)])
        dados = pedido._gz_dados_salvos()["dados"]
        self.enviados.clear()
        r = self._corrigir(pedido, titular=dados, autor=recepcao, celular="(48) 99777-1010")
        self.assertTrue(r["mudou"], r)
        self.env.invalidate_all()
        self.assertEqual(pedido.celular, "48997771010")
        self.assertIn("997771010", _digitos(pedido.titular_id.phone),
                      "o contato nascido no pedido acompanha")
        self.assertFalse(pedido._gz_acompanhar_ok(pessoal), "o link do contato anterior caiu")
        self.assertEqual(termo_antes.estado, "cancelado")
        novo = pedido.contrato_id
        self.assertNotEqual(novo, termo_antes)
        partes = novo.parte_ids.filtered(lambda p: p.papel == "contratante")
        self.assertIn("997771010", _digitos(partes[:1].telefone), "o termo vai ao celular novo")
        self._rodar_fila()
        self.assertTrue(self.enviados, "a correção avisa o celular novo")
        self.assertFalse([f for f, _t in self.enviados if "996660606" in _digitos(f)],
                         "nada vai ao número anterior")
        self.assertFalse(self.diretos, "sem aviso ao contato anterior (antes da assinatura)")
        self._assinar(pedido, "Carlos Pereira Dias")
        with self.assertRaisesRegex(UserError, "Depois de assinado"):
            self._corrigir(pedido, titular=pedido._gz_dados_salvos()["dados"], autor=recepcao,
                           celular="(48) 99777-2020")


    def test_q3_email_da_equipe_recusado_nas_duas_portas(self):
        """Revisão (Importante 4; SEG-3): o e-mail de alguém da equipe — aqui, de usuário
        INATIVO — é recusado no site com a frase neutra (a regra do núcleo,
        `_gz_email_conferir`): na tela do celular e nos dados do titular. Nada é gravado antes
        da recusa. Base: ia para `t_email` e, no CPF novo, para o contato."""
        equipe = new_test_user(self.env, login="n2b.site.equipe@convsul.test",
                               groups="base.group_user")
        equipe.active = False
        r = self._rpc("/adesao/api/identificar", cpf=CPF_NOVO, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        recusa = self._rpc("/adesao/api/celular", email="N2B.Site.Equipe@convsul.test",
                           celular="(48) 99666-0707")
        self.assertFalse(recusa["ok"])
        self.assertIn("não pode ser usado neste pedido", recusa["erro"])
        self.assertNotIn("usuário", recusa["erro"])
        [pedido] = self._pedidos(CPF_NOVO)
        self.assertFalse(pedido.t_email)
        self.assertFalse(pedido.celular_novo_pendente, "nada gravado antes da recusa")
        c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com",
                      celular="(48) 99666-0707")
        self.assertTrue(c["ok"], c)
        self.assertTrue(self._rpc("/adesao/api/codigo", codigo=self._codigo())["ok"])
        dados = dict(DADOS_TITULAR, email="n2b.site.equipe@convsul.test")
        recusa = self._rpc("/adesao/api/titular", dados=dados)
        self.assertFalse(recusa["ok"])
        self.assertIn("não pode ser usado neste pedido", recusa["erro"])
        pedido.invalidate_recordset()
        self.assertEqual(pedido.t_email, "titular.fw2@example.com")

    def test_q3_email_da_equipe_pelo_parcial_recusado_no_titular_e_no_envio(self):
        """Re-revisão 2 (quebra 1): o "salvar a cada Continuar" (`/adesao/api/titular_parcial`)
        grava o e-mail sem conferir; o e-mail de alguém da equipe gravado assim é recusado no
        `titular` e no `enviar`, com a frase neutra. Base: o `t_email` gravado contava como "não
        muda" e passava nos dois."""
        equipe = new_test_user(self.env, login="n2b.parcial.equipe@convsul.test",
                               groups="base.group_user")
        self._ate_o_codigo(CPF_NOVO, celular="(48) 99666-0909")
        dados = dict(DADOS_TITULAR, email=equipe.login)
        self.assertTrue(self._rpc("/adesao/api/titular_parcial", dados=dados)["ok"])
        [pedido] = self._pedidos(CPF_NOVO)
        self.assertEqual(pedido.t_email, equipe.login, "o parcial grava sem conferir")
        for rota, params in (("/adesao/api/titular", {"dados": dados}),
                             ("/adesao/api/enviar", {"dependentes": [], "aceite": True})):
            with self.subTest(rota=rota):
                recusa = self._rpc(rota, **params)
                self.assertFalse(recusa["ok"], recusa)
                self.assertIn("não pode ser usado neste pedido", recusa["erro"])
                self.assertNotIn("usuário", recusa["erro"])

    def test_o7_corrige_so_o_email_antes_de_assinar(self):
        """Menor 8: a recepção corrige SÓ o e-mail do pré-cadastro, antes da assinatura: o e-mail
        do pedido e o do contato nascido nele mudam, o link pessoal antigo cai e o termo é
        refeito."""
        self._ate_o_codigo(CPF_NOVO, celular="(48) 99666-0808")
        self._enviar_cadastro("Carlos Pereira Dias")
        [pedido] = self._pedidos(CPF_NOVO)
        self._em_assinatura(pedido)
        termo_antes = pedido.contrato_id
        pessoal = pedido._gz_link_acompanhar().rsplit("/", 1)[1]
        recepcao = new_test_user(self.env, login="n2b_recepcao_email", groups="base.group_user",
                                 company_id=self.unidade.id,
                                 company_ids=[(6, 0, self.unidade.ids)])
        dados = dict(pedido._gz_dados_salvos()["dados"], email="carlos.novo@example.com")
        r = self._corrigir(pedido, titular=dados, autor=recepcao)
        self.assertTrue(r["mudou"], r)
        self.env.invalidate_all()
        self.assertEqual(pedido.t_email, "carlos.novo@example.com")
        self.assertEqual(pedido.titular_id.email, "carlos.novo@example.com")
        self.assertFalse(pedido._gz_acompanhar_ok(pessoal), "o link do contato anterior caiu")
        self.assertEqual(termo_antes.estado, "cancelado")


@tagged("post_install", "-at_install", "gz_0811_n2b")
class TestContatoAdesaoCopia(_Contato, HttpCase):
    """A 2ª via com o link PRÓPRIO da cópia (revisão do N2b, Importante 5: decisão do
    coordenador) — o documento eletrônico ou em papel, 30 dias a partir do envio."""

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = CHROME

    def _assinado(self, papel=False):
        """Um termo de inclusão assinado há 60 dias (o link do gz_sign já não serviria o PDF):
        eletrônico (o PDF final no pedido de assinatura) ou em papel (o documento anexado)."""
        termo = self.env["gz.contrato"].sudo().create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": self.unidade.id, "vinculo_id": self.vinculo.id,
            "parte_ids": [(0, 0, {"papel": "contratante", "partner_id": self.titular.id,
                                  "nome": self.titular.name})]})
        final = b"%PDF-1.4\n% N2b " + secrets.token_hex(8).encode() + b"\n%%EOF\n"
        valores = {"estado": "assinado", "efeito_estado": "executado",
                   "data_assinatura": fields.Datetime.now() - timedelta(days=60)}
        if papel:
            valores.update(assinatura_meio="papel", papel_documento=base64.b64encode(final),
                           papel_nome="termo-papel.pdf", papel_mimetype="application/pdf")
        else:
            valores["request_id"] = self.env["gz.sign.request"].sudo().create({
                "documento": base64.b64encode(b"%PDF-1.4 original"),
                "documento_nome": "termo.pdf", "company_id": self.unidade.id,
                "res_model": "gz.contrato", "res_id": termo.id, "state": "assinado",
                "documento_assinado": base64.b64encode(final),
                "documento_assinado_nome": "assinado_%s.pdf" % termo.id}).id
        termo.with_context(gz_contrato_interno=True).write(valores)
        return termo, final

    def _segunda_via(self, termo):
        envio = self.env["gz.clinica.adesao"]._gz_avisar(
            "segunda_via", chave="segunda_via:%s:1" % termo.id, pessoa=self.titular,
            empresa=self.unidade, imediato=True, manual=True, contexto={"contrato_id": termo.id})
        self.assertTrue(envio._gz_enviar(), envio.erro)
        _fone, texto = self.enviados[-1]
        return texto, re.search(r"/adesao/copia/([\w-]+)", texto).group(1)

    def _copia(self, termo):
        return self.env["gz.clinica.adesao.copia"].sudo().search([("contrato_id", "=", termo.id)])

    def test_segunda_via_abre_o_documento_eletronico_e_o_papel(self):
        """O caminho positivo: o texto do PRD A5 ("O link vale por 30 dias:"), o link próprio
        nascido no envio (30 dias a partir dele) e o documento que abre — do termo eletrônico
        assinado há 60 dias e do termo em PAPEL —, com `no-store`, `no-referrer` e a abertura
        registrada. Base: o papel e o assinado há mais de 30 dias eram descartados, e o texto
        dizia "O link vale até …"."""
        for papel in (False, True):
            with self.subTest(papel=papel):
                termo, final = self._assinado(papel=papel)
                texto, token = self._segunda_via(termo)
                self.assertTrue(texto.startswith("Marina, aqui está a cópia do termo de inclusão "
                                                 "do seu convênio"), texto)
                self.assertIn("É só uma cópia: não precisa assinar nada.\nO link vale por 30 "
                              "dias:\n", texto)
                copia = self._copia(termo)
                self.assertAlmostEqual(copia.expira_em, fields.Datetime.now() + timedelta(days=30),
                                       delta=timedelta(minutes=5))
                resposta = self.url_open("/adesao/copia/%s" % token)
                self.assertEqual(resposta.status_code, 200)
                self.assertEqual(resposta.content, final)
                self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
                self.assertEqual(resposta.headers.get("Referrer-Policy"), "no-referrer")
                self.assertEqual(copia.acesso_ids.mapped("resultado"), ["aberto"])

    def test_segunda_via_vencida_invalida_e_robo_dao_a_mesma_pagina_neutra(self):
        """O link vencido, um token inexistente e a pré-visualização de link (HEAD, robô): a MESMA
        página neutra, sem o documento; o vencido fica registrado, o robô não. A cópia vai só a
        quem é parte do termo."""
        termo, final = self._assinado()
        _texto, token = self._segunda_via(termo)
        copia = self._copia(termo)
        for robo in (self.url_open("/adesao/copia/%s" % token, method="HEAD"),
                     self.url_open("/adesao/copia/%s" % token,
                                   headers={"User-Agent": "WhatsApp/2.24.21.80 A"})):
            self.assertEqual(robo.status_code, 404)
            self.assertNotIn(final, robo.content)
        self.assertFalse(copia.acesso_ids, "a pré-visualização não abre nem registra")
        copia.write({"expira_em": fields.Datetime.now() - timedelta(seconds=1)})
        vencido = self.url_open("/adesao/copia/%s" % token)
        invalido = self.url_open("/adesao/copia/%s" % ("x" * 43))
        for resposta in (vencido, invalido):
            self.assertEqual(resposta.status_code, 404)
            self.assertNotIn(final, resposta.content)
            self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
            self.assertEqual(resposta.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(vencido.content, invalido.content, "a mesma página")
        self.assertEqual(copia.acesso_ids.mapped("resultado"), ["vencido"])
        outra, _vinculo = self._cenario(self.env, cpf=cpf_de_teste("Fora do Termo N2b"),
                                        sufixo=" Fora N2b")
        fora = self.env["gz.clinica.adesao"]._gz_avisar(
            "segunda_via", chave="segunda_via:fora", pessoa=outra, empresa=self.unidade,
            imediato=True, manual=True, contexto={"contrato_id": termo.id})
        fora._gz_enviar()
        self.assertEqual(fora.estado, "cancelado")
        self.assertIn("quem é parte do termo", fora.erro)


    # ── re-revisão (rodada 2): revogar, teto e guarda, só celular ──────
    def _aberta(self):
        termo, _final = self._assinado()
        _texto, token = self._segunda_via(termo)
        self.assertEqual(self.url_open("/adesao/copia/%s" % token).status_code, 200)
        return termo, token

    def _caiu(self, termo, token):
        self.assertEqual(self.url_open("/adesao/copia/%s" % token).status_code, 404)
        self.assertEqual(self._copia(termo).acesso_ids.mapped("resultado"),
                         ["revogada", "aberto"])

    def test_copia_cai_no_nao_pediu(self):
        """Importante 3: o "Não pediu esta cópia" (o método do servidor que o R-FAM chama,
        `gz.clinica.adesao.copia._gz_revogar_da_pessoa`): o link aberto deixa de abrir na
        requisição seguinte, com quem revogou e por quê. Base: não havia como revogar."""
        termo, token = self._aberta()
        Copia = self.env["gz.clinica.adesao.copia"]
        self.assertEqual(Copia._gz_revogar_da_pessoa(self.titular, "não pediu esta cópia",
                                                     autor=self.admin), 1)
        self._caiu(termo, token)
        self.assertEqual((self._copia(termo).revogada_por_id, self._copia(termo).revogada_motivo),
                         (self.admin, "não pediu esta cópia"))

    def test_copia_cai_na_troca_de_contato(self):
        """Importante 3: a troca de contato derruba o link de cópia da pessoa (linha no registro
        da troca). Base: continuava abrindo por 30 dias."""
        termo, token = self._aberta()
        troca = self._trocar()
        self.assertIn("link de cópia de termo", troca.revogados or "")
        self._caiu(termo, token)

    def test_copia_cai_no_numero_errado_do_cadastro(self):
        """Importante 3: o "Número errado" do celular do CADASTRO derruba o link de cópia que foi
        a ele. Base: continuava abrindo."""
        termo, token = self._aberta()
        self._pedido()._gz_marcar_numero_errado(self.admin)
        self._caiu(termo, token)

    def test_copia_teto_por_hora_e_guarda_de_12_meses(self):
        """Menor 6: a mesma cópia abre até `ABERTURAS_HORA` vezes por hora (depois, a página
        neutra, e o teto fica registrado UMA vez); o registro das aberturas não se apaga, salvo o
        expurgo do que passou de 12 meses."""
        from ..models.copia_termo import ABERTURAS_HORA   # aqui: a prova do vermelho carrega o arquivo
        termo, final = self._assinado()
        _texto, token = self._segunda_via(termo)
        url = "/adesao/copia/%s" % token
        for _vez in range(ABERTURAS_HORA):
            self.assertEqual(self.url_open(url).content, final)
        for _vez in range(2):
            resposta = self.url_open(url)
            self.assertEqual(resposta.status_code, 404)
            self.assertNotIn(final, resposta.content)
        copia = self._copia(termo)
        resultados = copia.acesso_ids.mapped("resultado")
        self.assertEqual((resultados.count("aberto"), resultados.count("limite")),
                         (ABERTURAS_HORA, 1))
        with self.assertRaises(UserError):
            copia.acesso_ids[:1].unlink()
        velho = copia.acesso_ids[-1:]
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_clinica_adesao_copia_acesso SET create_date = %s "
                            "WHERE id = %s", (fields.Datetime.now() - timedelta(days=366), velho.id))
        self.env.invalidate_all()
        self.env["gz.clinica.adesao.copia"]._gz_expurgar()
        self.assertFalse(velho.exists())
        self.assertEqual(len(copia.acesso_ids), ABERTURAS_HORA)

    def test_expurgo_guarda_a_copia_velha_com_abertura_recente(self):
        """Re-revisão 2 (quebra 2): a cópia vencida há mais de 12 meses só sai quando a ÚLTIMA
        abertura dela também passou do prazo — a tentativa recente fica os 12 meses dela."""
        termo, _final = self._assinado()
        _texto, token = self._segunda_via(termo)
        copia = self._copia(termo)
        copia.write({"expira_em": fields.Datetime.now() - timedelta(days=400)})
        self.assertEqual(self.url_open("/adesao/copia/%s" % token).status_code, 404)
        recente = copia.acesso_ids
        self.assertEqual(recente.mapped("resultado"), ["vencido"])
        Copia = self.env["gz.clinica.adesao.copia"]
        Copia._gz_expurgar()
        self.assertTrue(copia.exists() and recente.exists(), "a abertura recente fica")
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_clinica_adesao_copia_acesso SET create_date = %s "
                            "WHERE id = %s", (fields.Datetime.now() - timedelta(days=366),
                                              recente.id))
        self.env.invalidate_all()
        Copia._gz_expurgar()
        self.assertFalse(copia.exists(), "sem abertura no prazo, a cópia velha sai")

    def test_copia_so_vale_quando_a_mensagem_sai(self):
        """Re-revisão (Out-of-scope): com FIXO no cadastro, a 2ª via não sai e não monta cópia;
        com o WhatsApp recusando o envio, a cópia montada no texto não vale. Base: a cópia órfã
        abria por 30 dias sem nunca ter sido entregue."""
        termo, _final = self._assinado()
        Adesao = self.env["gz.clinica.adesao"]
        contato_de_teste(self.titular, phone="(48) 3434-5566")
        fixo = Adesao._gz_avisar("segunda_via", chave="segunda_via:fixo", pessoa=self.titular,
                                 empresa=self.unidade, imediato=True, manual=True,
                                 contexto={"contrato_id": termo.id})
        self.assertFalse(fixo._gz_enviar())
        self.assertFalse(self._copia(termo), "sem celular, nenhuma cópia")
        contato_de_teste(self.titular, phone="+55 48 99988-7766")
        with patch(ENVIO, side_effect=lambda *_a, **_k: {"status": "failed", "error": "teste"}):
            falhou = Adesao._gz_avisar("segunda_via", chave="segunda_via:falha",
                                       pessoa=self.titular, empresa=self.unidade, imediato=True,
                                       manual=True, contexto={"contrato_id": termo.id})
            self.assertFalse(falhou._gz_enviar())
        copia = self._copia(termo)
        self.assertEqual(len(copia), 1)
        self.assertFalse(copia.ativa, "a mensagem não saiu: o link não vale")


@tagged("post_install", "-at_install", "gz_0811_n2b")
class TestContatoAdesaoTermo(TransactionCase, _Jornada):
    """A troca de contato com o termo REAL em assinatura (gerado e posto em assinatura pelo
    gz_sign, como em `test_jornada`): UM "assinar" por troca. A ponte `gz_contratos_clinica`
    (obra 0811, N2a) reentrega o link do gz_sign na mesma troca — pela origem
    (`_gz_sign_entrega_propria`), que não põe outro na fila."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        self._preparar_jornada()
        self.admin = self.env.ref("base.user_admin")
        self.diretos = []
        direto = patch.object(type(self.env["gz.clinica.contato.troca"]), "_gz_whatsapp",
                              lambda _troca, fone, texto: self.diretos.append((fone, texto))
                              or {"ok": True, "motivo": ""})
        direto.start()
        self.addCleanup(direto.stop)

    def _sem_janela(self, unidade):
        unidade.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})

    def _assinar_na_fila(self, adesao):
        adesao.invalidate_recordset(["envio_ids"])
        return adesao.envio_ids.filtered(lambda e: e.momento == "assinar")

    def _trocar(self, titular, unidade, celular):
        return titular._gz_atualizar_contato(
            celular=celular, autor=self.admin, unidade=unidade, como="presente",
            documento_conferido=True, prova=_prova(celular=celular))

    def test_uma_troca_um_assinar_ao_contato_novo(self):
        """Pedido de inclusão com o termo em assinatura: a troca de contato põe UM "assinar" na
        fila — manual (a troca é ato da equipe: sai também no modo restrito, o padrão) —, que sai
        ao celular novo com o link pessoal; nada vai ao número antigo. Nos dois modos do WhatsApp.
        Base (com a ponte): a reentrega do link punha outro "assinar" (no restrito, retido)."""
        outra, outro_vinculo = self._cenario(self.env, cpf=cpf_de_teste("Titular Restrito N2b"),
                                             sufixo=" Restrito N2b")
        for modo, titular, vinculo, novo in (
                ("normal", self.titular, self.vinculo, "48988776655"),
                ("restrito", outra, outro_vinculo, "48988771122")):
            with self.subTest(modo=modo):
                unidade = vinculo.convenio_id.convenio_company_id
                self._sem_janela(unidade)
                self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", modo)
                adesao = self._enviado(titular=titular, vinculo=vinculo)
                self._rodar()
                antes = self._assinar_na_fila(adesao)
                self.envios.clear()
                self._trocar(titular, unidade, novo)
                assinar = self._assinar_na_fila(adesao) - antes
                self.assertEqual(len(assinar), 1, assinar.mapped("chave"))
                self.assertTrue(assinar.manual, "a troca é ato da equipe")
                self.assertEqual(assinar.estado, "pendente")
                self._rodar()
                ao_novo = [e for e in self.envios if _digitos(e["fone"]).endswith(novo[-9:])]
                self.assertEqual(len(ao_novo), 1, self.envios)
                self.assertRegex(ao_novo[0]["texto"], r"/adesao/r/%s/[\w-]+" % adesao.id)
                self.assertFalse([e for e in self.envios
                                  if _digitos(e["fone"]).endswith(ANTIGO[-9:])],
                                 "nada ao número antigo")

    def test_reentrega_do_link_dentro_da_troca_nao_poe_outro_assinar(self):
        """A reentrega do link do gz_sign DENTRO da troca (a marca do núcleo `gz_contato_troca`,
        o caminho da ponte): a origem (o pedido) assume a entrega e não põe "assinar" na fila — o
        da troca é o do pedido. Fora da troca (o "Reenviar" de sempre), põe. Base: punha nos dois."""
        adesao = self._enviado()
        self._rodar()
        contrato = adesao.contrato_id
        assinante = self._signatario(contrato)
        pedido = contrato.request_id.sudo()
        pedido.with_context(gz_contato_troca=marca_do_servidor())._gz_entregar_links(
            assinante, reenvio=True)
        self.assertFalse(self._assinar_na_fila(adesao), "dentro da troca, nada na fila")
        pedido._gz_entregar_links(assinante, reenvio=True)
        self.assertEqual(len(self._assinar_na_fila(adesao)), 1, "o Reenviar de sempre põe")

    def test_troca_com_termo_vencido_nao_manda_assinar(self):
        """O prazo do termo venceu (o pedido voltou à conferência): a troca derruba os links, mas
        não manda "assinar" — o termo vencido não se assina; o novo é da equipe ("Reenviar"),
        como na ponte. Base: mandava "assinar" para um termo que não se assina."""
        self._sem_janela(self.unidade)
        adesao = self._enviado()
        self._vencer(adesao.contrato_id)
        self._rodar()
        self.assertEqual((adesao.estado, adesao.termo_alerta), ("pendente", "vencido"))
        self._trocar(self.titular, self.unidade, "48988776655")
        self.assertFalse(self._assinar_na_fila(adesao))
