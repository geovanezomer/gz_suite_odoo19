# -*- coding: utf-8 -*-
"""FH3 (20/10/2026, pacote 2010a): a mensagem clínica em LISTA BRANCA e o anexo dela protegido.

Achados da auditoria de segurança 2010a (`auditoria_adesao_1610a.md`, H2-M1, H2-B2, H2-B1;
reprodutor `aud_h2x`, testes `t_08`, `t_13`, `t_14`):

1. **H2-M1 — data e autor da mensagem clínica se reescreviam por RPC.** A FH2 travou o
   "desmarcar" e o conteúdo (`body`, `subject`, `attachment_ids`). O resto passava: o AUTOR, nos 7
   perfis, regravava `date` (retrodatar), `author_id` (atribuir a outro profissional),
   `email_from`, `is_internal` e `partner_ids` (`t_08`); e OUTROS perfis — quem grava a ficha ou
   a consulta — regravavam data e autor da mensagem do médico (`t_13`).
2. **H2-B2 — o administrador do sistema movia ou soltava a mensagem clínica da consulta**
   (`write({"res_id": outra})` e `message_ids: [Command.unlink(id)]`, `t_14`): o `mail` só exige
   `is_system` para `model`/`res_id`, e a decisão 3 da FH2 barra também o administrador fora de
   `sudo`.
   Correção dos dois: no `write` da mensagem clínica, fora do servidor, só a lista branca
   (`mail_message_clinico.CAMPOS_LIVRES`: estrela e fixar — conferido no `mail` do Odoo 19).
   Guardas: estrela, fixar, reagir, marcar como lida e postar continuam (pelo ORM e pela rota).
3. **H2-B1 — o anexo da mensagem clínica na ficha do paciente não era protegido.** O
   `message_post` passa o anexo para `res_model = res.partner`, fora dos modelos clínicos: a
   recepção e o gestor trocavam o conteúdo (`datas`) e apagavam o PDF (`t_13`); pelo chatter, a
   rota `/mail/attachment/delete` (em `sudo`) apagava. Agora o anexo de mensagem clínica é anexo de
   prontuário (`prontuario_inviolavel.AnexoClinicoInviolavel`): trocar e apagar só com a válvula do
   expurgo; mudar de registro, só o servidor (a mesclagem de contatos continua).

Rodar: --test-tags gz_up_fh3
"""
import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from .comum import marca_do_servidor

#: perfis da clínica (`gz_clinica/security/security.xml`) — todos interno (`base.group_user`)
PERFIS = {
    "recepcao": "gz_clinica.group_recepcao",
    "enfermagem": "gz_clinica.group_enfermagem",
    "medico": "gz_clinica.group_medico",
    "dentista": "gz_clinica.group_dentista",
    "gestor": "gz_clinica.group_gestor,base.group_partner_manager",
    "configuracao": "gz_clinica.group_configuracao,gz_clinica.group_gestor",
    "admin": "base.group_system",
}
TEXTO = "Triagem concluída — PA 150/130 | SpO2 50%"
PDF = base64.b64encode(b"%PDF-1.4 receita de teste FH3")


def _usuarios(env, prefixo):
    empresa = env.company
    return {
        nome: new_test_user(env, login="%s_%s" % (prefixo, nome),
                            name="%s %s" % (prefixo.upper(), nome.title()),
                            email="%s_%s@exemplo.test" % (prefixo, nome),
                            groups="base.group_user," + grupos, notification_type="inbox",
                            company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
        for nome, grupos in PERFIS.items()}


def _registro_clinico(documento, usuario, texto=TEXTO, anexo=False, **kwargs):
    """O rastro do atendimento, como `consulta_fluxo._gz_registrar_no_paciente` o deixa: `sudo`
    com o usuário de quem moveu o fluxo (o autor é ele), nota interna. Com `anexo`, o arquivo sobe
    como o chatter o sobe (do autor, num rascunho) e o `message_post` o passa ao documento."""
    if anexo:
        arquivo = documento.env["ir.attachment"].with_user(usuario).sudo().create({
            "name": "receita.pdf", "datas": PDF, "res_model": "mail.compose.message",
            "res_id": 0, "mimetype": "application/pdf"})
        kwargs["attachment_ids"] = arquivo.ids
    msg = documento.with_user(usuario).sudo().with_context(gz_registro_clinico=True).message_post(
        body=texto, message_type="comment", subtype_xmlid="mail.mt_note",
        author_id=usuario.partner_id.id, **kwargs)
    msg = documento.env["mail.message"].browse(msg.id)
    assert msg.gz_clinico, "premissa: a mensagem é clínica"
    return msg


class _Cenario:

    @classmethod
    def _montar(cls, prefixo):
        env = cls.env
        cls.u = _usuarios(env, prefixo)
        cls.paciente = env["res.partner"].create({
            "name": "Paciente %s" % prefixo.upper(), "is_paciente": True})
        cls.outro = env["res.partner"].create({"name": "Outra Pessoa %s" % prefixo.upper()})
        # A consulta é do médico (a regra `rule_consulta_profissional` só lhe mostra as dele).
        cls.prof = env["hr.employee"].create({
            "name": "Dra. %s" % prefixo.upper(), "is_profissional_saude": True,
            "tipo_profissional": "medico", "user_id": cls.u["medico"].id})
        cls.consulta = cls._nova_consulta(1)
        cls.outra_consulta = cls._nova_consulta(2)

    @classmethod
    def _nova_consulta(cls, dias):
        return cls.env["gz.clinica.consulta"].create({
            "paciente_id": cls.paciente.id, "profissional_id": cls.prof.id,
            "data_hora": fields.Datetime.now() + timedelta(days=dias)})

    def _passou(self, fazer, *args):
        """`fazer(*args)` passou? A recusa (`UserError`; o `AccessError` é um) volta `False`.
        Sempre desfeito por savepoint: a medida de um perfil não suja a do seguinte."""
        try:
            with self.env.cr.savepoint() as ponto:
                fazer(*args)
                self.env.flush_all()
                ponto.rollback()
        except UserError:
            self.env.invalidate_all()
            return False
        self.env.invalidate_all()
        return True

    def _campos_do_registro(self, msg):
        """O que não pode mudar fora do servidor (`t_08` e `t_14` do auditor)."""
        pai = self.consulta.message_post(body="Mensagem anterior", message_type="comment")
        return {
            "date": "2020-01-01 00:00:00",
            "author_id": self.outro.id,
            "email_from": "outra@exemplo.test",
            "is_internal": False,
            "partner_ids": [Command.link(self.outro.id)],
            "message_type": "notification",
            "subtype_id": self.env.ref("mail.mt_comment").id,
            "record_name": "Outro registro",
            "parent_id": pai.id,
            "reply_to": "outra@exemplo.test",
        }


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Fora do servidor, a mensagem clínica só aceita a lista branca
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh3")
class TestFH3ListaBranca(_Cenario, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar("fh3")

    def test_o_autor_nao_regrava_data_autor_nem_destinatarios(self):
        """H2-M1 (`t_08`): cada perfil como AUTOR, na ficha e na consulta. Na `h2` passavam
        `date`, `author_id`, `email_from`, `is_internal` e `partner_ids` nos 7 perfis (e, na
        consulta, fora da trilha do `account`, também tipo e subtipo)."""
        for onde, documento in (("ficha", self.paciente), ("consulta", self.consulta)):
            for quem, usuario in self.u.items():
                msg = _registro_clinico(documento, usuario)
                for campo, valor in self._campos_do_registro(msg).items():
                    with self.subTest(onde=onde, quem=quem, campo=campo):
                        self.assertFalse(
                            self._passou(msg.with_user(usuario).write, {campo: valor}),
                            "o autor regravou %s da mensagem clínica" % campo)

    def test_outros_perfis_nao_regravam_data_nem_autor(self):
        """H2-M1 (`t_13`): a mensagem do MÉDICO, mexida por quem grava o documento. Na `h2`:
        na ficha, recepção, gestor e admin; na consulta, recepção, enfermagem, gestor,
        configuração e admin."""
        for onde, documento in (("ficha", self.paciente), ("consulta", self.consulta)):
            for quem, usuario in self.u.items():
                if quem == "medico":
                    continue
                msg = _registro_clinico(documento, self.u["medico"])
                for campo, valor in (("date", "2020-01-01 00:00:00"),
                                     ("author_id", self.outro.id)):
                    with self.subTest(onde=onde, quem=quem, campo=campo):
                        self.assertFalse(
                            self._passou(msg.with_user(usuario).write, {campo: valor}),
                            "%s regravou %s da mensagem do médico" % (quem, campo))

    def test_o_administrador_nao_move_nem_solta_a_mensagem(self):
        """H2-B2 (`t_14`): `res_id`/`model` e o comando que solta a mensagem do documento
        (`message_ids: [Command.unlink(id)]`, que grava `res_id`). Na `h2` o `mail` barrava a
        recepção e o gestor ("Only administrators…") e deixava o `base.group_system`."""
        for quem in ("recepcao", "gestor", "admin"):
            usuario = self.u[quem]
            msg = _registro_clinico(self.consulta, self.u["medico"])
            for nome, fazer, args in (
                    ("res_id", msg.with_user(usuario).write, ({"res_id": self.outra_consulta.id},)),
                    ("model", msg.with_user(usuario).write,
                     ({"model": "res.partner", "res_id": self.paciente.id},)),
                    ("soltar", self.consulta.with_user(usuario).write,
                     ({"message_ids": [Command.unlink(msg.id)]},))):
                with self.subTest(quem=quem, op=nome):
                    self.assertFalse(self._passou(fazer, *args),
                                     "%s tirou a mensagem clínica da consulta (%s)" % (quem, nome))
                    self.assertEqual((msg.model, msg.res_id),
                                     ("gz.clinica.consulta", self.consulta.id))

    def test_estrela_fixar_reagir_marcar_como_lida_e_postar_continuam(self):
        """Guarda: o uso normal do chatter numa mensagem clínica. Estrela (`toggle_message_starred`,
        `unstar_all`), reação (`_message_reaction`, como a rota `/mail/message/reaction` chama),
        marcar como lida (`set_message_done`, `mark_all_as_read`), a lista branca gravada direto
        (`starred_partner_ids`, `pinned_at`), o `write` vazio e postar com anexo."""
        Guest = self.env["mail.guest"]
        medico, recepcao = self.u["medico"], self.u["recepcao"]
        for onde, documento in (("ficha", self.paciente), ("consulta", self.consulta)):
            with self.subTest(onde=onde):
                msg = _registro_clinico(documento, medico, partner_ids=recepcao.partner_id.ids)
                for usuario in (medico, recepcao):
                    minha = msg.with_user(usuario)
                    minha.toggle_message_starred()
                    self.assertTrue(minha.starred)
                    minha.toggle_message_starred()
                    self.assertFalse(minha.starred)
                    minha.toggle_message_starred()
                    self.env["mail.message"].with_user(usuario).unstar_all()
                    self.assertFalse(minha.starred)
                    minha.sudo()._message_reaction("👍", "add", usuario.partner_id, Guest)
                    self.assertIn(usuario.partner_id, msg.reaction_ids.partner_id)
                    minha.sudo()._message_reaction("👍", "remove", usuario.partner_id, Guest)
                    self.assertNotIn(usuario.partner_id, msg.reaction_ids.partner_id)
                    minha.write({"starred_partner_ids": [Command.link(usuario.partner_id.id)]})
                    self.assertTrue(minha.starred)
                    minha.write({"pinned_at": fields.Datetime.now()})
                    self.assertTrue(msg.pinned_at)
                    minha.write({"pinned_at": False, "gz_clinico": True})
                    minha.write({})
                aviso = msg.notification_ids.filtered(
                    lambda n: n.res_partner_id == recepcao.partner_id)
                self.assertTrue(aviso, "premissa: a recepção recebeu a mensagem")
                self.assertFalse(aviso.is_read)
                msg.with_user(recepcao).set_message_done()
                self.assertTrue(aviso.is_read)
                aviso.sudo().is_read = False
                self.env["mail.message"].with_user(recepcao).mark_all_as_read()
                self.assertTrue(aviso.is_read)
                self.assertTrue(msg.gz_clinico)
                self.assertIn("SpO2 50%", str(msg.body))
        # Postar continua: o médico na consulta (sem `sudo`), com anexo; o rastro com anexo na ficha.
        arquivo = self.env["ir.attachment"].with_user(medico).create({
            "name": "laudo.pdf", "datas": PDF, "res_model": "mail.compose.message", "res_id": 0})
        nota = self.consulta.with_user(medico).message_post(
            body="Evolução", message_type="comment", subtype_xmlid="mail.mt_note",
            attachment_ids=arquivo.ids)
        self.assertTrue(nota.gz_clinico)
        self.assertEqual(nota.attachment_ids, arquivo)
        self.assertEqual((arquivo.res_model, arquivo.res_id),
                         ("gz.clinica.consulta", self.consulta.id))
        na_ficha = _registro_clinico(self.paciente, recepcao, anexo=True)
        self.assertEqual(na_ficha.attachment_ids.res_model, "res.partner")

    def test_o_servidor_e_o_recado_comum_continuam(self):
        """Guarda: o recado comum segue livre para o autor (data, destinatário, assunto); o
        servidor (`sudo`) regrava e move a mensagem clínica (correção de dado, mesclagem)."""
        recepcao = self.u["recepcao"]
        recado = self.paciente.with_user(recepcao).message_post(
            body="Paciente pediu para ligar", message_type="comment")
        recado = self.env["mail.message"].browse(recado.id)
        self.assertFalse(recado.gz_clinico)
        recado.with_user(recepcao).write({
            "subject": "Retorno", "partner_ids": [Command.link(self.outro.id)]})
        self.assertEqual(recado.subject, "Retorno")
        self.assertIn(self.outro, recado.partner_ids)

        msg = _registro_clinico(self.consulta, self.u["medico"])
        msg.sudo().write({"date": "2020-01-01 00:00:00", "author_id": self.outro.id,
                          "res_id": self.outra_consulta.id})
        self.assertEqual(msg.author_id, self.outro)
        self.assertEqual(msg.res_id, self.outra_consulta.id)
        self.assertTrue(str(msg.date).startswith("2020"))


# ═══════════════════════════════════════════════════════════════════════════════
# 2. O anexo da mensagem clínica é anexo de prontuário
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh3")
class TestFH3AnexoDaMensagemClinica(_Cenario, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar("fh3a")

    def test_o_anexo_da_mensagem_clinica_na_ficha_nao_se_troca_nem_se_apaga(self):
        """H2-B1 (`t_13`): o PDF de uma mensagem clínica do médico na ficha do paciente. Na `h2`
        a recepção e o gestor (e o administrador) trocavam o conteúdo e apagavam."""
        for quem in ("recepcao", "gestor", "admin"):
            usuario = self.u[quem]
            msg = _registro_clinico(self.paciente, self.u["medico"], anexo=True)
            anexo = msg.attachment_ids
            self.assertEqual(anexo.res_model, "res.partner")
            meu = anexo.with_user(usuario)
            for op, fazer, args in (
                    ("trocar", meu.write, ({"datas": base64.b64encode(b"trocado")},)),
                    ("trocar_raw", meu.write, ({"raw": b"trocado"},)),
                    ("mudar_de_registro", meu.write, ({"res_id": self.outro.id},)),
                    ("apagar", meu.unlink, ())):
                with self.subTest(quem=quem, op=op):
                    self.assertFalse(self._passou(fazer, *args),
                                     "%s mexeu no anexo da mensagem clínica (%s)" % (quem, op))
                    self.assertTrue(anexo.exists())
                    self.assertEqual(anexo.datas, PDF)
            with self.subTest(quem=quem, op="apagar_em_sudo"):
                # o caminho do chatter: `/mail/attachment/delete` apaga em `sudo`
                self.assertFalse(self._passou(meu.sudo()._delete_and_notify, msg))
                self.assertTrue(anexo.exists())

    def test_o_anexo_comum_o_expurgo_e_a_mesclagem_continuam(self):
        """Guardas: o anexo de um recado comum na ficha segue livre; a válvula do expurgo (a
        sentinela) apaga o da mensagem clínica; o servidor muda o registro dele junto com a
        mensagem (mesclagem de contatos, `base.partner.merge`, em `sudo`); o anexo de prontuário
        da consulta continua travado como antes."""
        recepcao = self.u["recepcao"]
        arquivo = self.env["ir.attachment"].with_user(recepcao).create({
            "name": "comprovante.pdf", "datas": PDF, "res_model": "mail.compose.message",
            "res_id": 0})
        recado = self.paciente.with_user(recepcao).message_post(
            body="Comprovante de endereço", message_type="comment", attachment_ids=arquivo.ids)
        self.assertFalse(recado.gz_clinico)
        arquivo.with_user(recepcao).write({"datas": base64.b64encode(b"versao nova")})
        arquivo.with_user(recepcao).unlink()
        self.assertFalse(arquivo.exists())

        msg = _registro_clinico(self.paciente, self.u["medico"], anexo=True)
        anexo = msg.attachment_ids
        anexo.with_context(gz_expurgo_retencao=marca_do_servidor()).unlink()
        self.assertFalse(anexo.exists())

        # mesclagem: o paciente duplicado (com a mensagem clínica e o anexo) entra no outro
        duplicado = self.env["res.partner"].create({"name": "Paciente FH3A", "is_paciente": True})
        msg = _registro_clinico(duplicado, self.u["medico"], anexo=True)
        anexo = msg.attachment_ids
        self.env["base.partner.merge.automatic.wizard"].sudo()._merge(
            [self.paciente.id, duplicado.id], self.paciente)
        self.assertFalse(duplicado.exists())
        self.assertEqual((msg.model, msg.res_id), ("res.partner", self.paciente.id))
        self.assertEqual((anexo.res_model, anexo.res_id), ("res.partner", self.paciente.id))
        self.assertTrue(msg.gz_clinico)

        do_prontuario = self.env["ir.attachment"].create({
            "name": "laudo.pdf", "datas": PDF, "res_model": "gz.clinica.consulta",
            "res_id": self.consulta.id})
        self.assertFalse(self._passou(do_prontuario.sudo().write, {"res_id": self.outra_consulta.id}))
        self.assertFalse(self._passou(do_prontuario.sudo().unlink))


# ═══════════════════════════════════════════════════════════════════════════════
# 3. Pela rota do cliente
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh3")
class TestFH3PelaRotaDoCliente(_Cenario, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar("fh3r")

    def _rpc(self, usuario, rota, params):
        self.env.flush_all()
        self.env.invalidate_all()       # a requisição usa o cache da transação do teste
        self.authenticate(usuario.login, usuario.login)
        resposta = self.opener.post("%s%s" % (self.base_url(), rota), json={
            "id": 0, "jsonrpc": "2.0", "method": "call", "params": params})
        resposta.raise_for_status()
        dados = resposta.json()
        self.env.invalidate_all()
        return dados.get("result"), (dados.get("error") or {}).get("data")

    def _call_kw(self, usuario, modelo, metodo, args):
        return self._rpc(usuario, "/web/dataset/call_kw/%s/%s" % (modelo, metodo), {
            "model": modelo, "method": metodo, "args": args,
            "kwargs": {"context": {"allowed_company_ids": self.env.company.ids}}})

    def test_data_autor_mover_e_anexo_pela_rota(self):
        """Vermelhos pela rota real: o médico retrodata a mensagem da consulta dele; o
        administrador a move; a recepção, autora de um rastro com anexo na ficha, apaga o anexo
        pelo chatter (`/mail/attachment/delete`)."""
        falhas = []
        medico, admin, recepcao = self.u["medico"], self.u["admin"], self.u["recepcao"]
        msg = _registro_clinico(self.consulta, medico)
        _res, erro = self._call_kw(medico, "mail.message", "write",
                                   [msg.ids, {"date": "2020-01-01 00:00:00"}])
        if not erro or str(msg.date).startswith("2020"):
            falhas.append("o médico retrodatou a mensagem clínica pela RPC (%s)" % msg.date)
        _res, erro = self._call_kw(admin, "mail.message", "write",
                                   [msg.ids, {"res_id": self.outra_consulta.id}])
        if not erro or msg.res_id != self.consulta.id:
            falhas.append("o administrador moveu a mensagem clínica pela RPC")
        na_ficha = _registro_clinico(self.paciente, recepcao, anexo=True)
        anexo = na_ficha.attachment_ids
        _res, erro = self._rpc(recepcao, "/mail/attachment/delete", {"attachment_id": anexo.id})
        if not erro or not anexo.exists():
            falhas.append("a recepção apagou pelo chatter o anexo da mensagem clínica")
        self.assertFalse(falhas, "\n".join(falhas))

    def test_postar_reagir_estrela_e_lida_pela_rota(self):
        """Guarda pela rota real: postar na consulta (`/mail/message/post`), reagir
        (`/mail/message/reaction`), estrela e marcar como lida (`call_kw`), numa mensagem
        clínica."""
        medico, recepcao = self.u["medico"], self.u["recepcao"]
        res, erro = self._rpc(medico, "/mail/message/post", {
            "thread_model": "gz.clinica.consulta", "thread_id": self.consulta.id,
            "post_data": {"body": "Evolução pela rota", "message_type": "comment",
                          "subtype_xmlid": "mail.mt_note"}})
        self.assertFalse(erro, erro)
        postada = self.env["mail.message"].browse(res["message_id"])
        self.assertTrue(postada.gz_clinico)
        msg = _registro_clinico(self.consulta, medico, partner_ids=recepcao.partner_id.ids)
        for usuario in (medico, recepcao):
            _res, erro = self._rpc(usuario, "/mail/message/reaction", {
                "message_id": msg.id, "content": "👍", "action": "add"})
            self.assertFalse(erro, erro)
            self.assertIn(usuario.partner_id, msg.reaction_ids.partner_id)
            _res, erro = self._call_kw(usuario, "mail.message", "toggle_message_starred",
                                       [msg.ids])
            self.assertFalse(erro, erro)
            self.assertIn(usuario.partner_id, msg.starred_partner_ids)
        _res, erro = self._call_kw(recepcao, "mail.message", "set_message_done", [msg.ids])
        self.assertFalse(erro, erro)
        aviso = msg.notification_ids.filtered(lambda n: n.res_partner_id == recepcao.partner_id)
        self.assertTrue(aviso.is_read)
        self.assertIn("SpO2 50%", str(msg.body))
