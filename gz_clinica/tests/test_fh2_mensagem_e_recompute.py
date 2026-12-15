# -*- coding: utf-8 -*-
"""FH2 (20/10/2026, pacote 2010a): a mensagem clínica não se desmarca e o recálculo é privado.

Pendências 1 e 2 da FH1 (`notas_h1.md`).

1. **`mail.message.gz_clinico` se desmarcava por RPC.** O campo é `readonly` só na tela. O autor de
   uma mensagem clínica (e quem pode gravar o documento dela — `mail.message._check_access`, no
   `addons/mail/models/mail_message.py`) gravava `gz_clinico=False` por `write` e, depois disso, a
   trava de `_check_can_update_message_content` não valia mais: a edição pelo lápis do chatter
   (`/mail/message/update_content`) reescrevia "SpO2 50%". Medido com cada perfil da clínica como
   AUTOR da mensagem (o rastro que `consulta_fluxo._gz_registrar_no_paciente` deixa na ficha: `sudo`
   com o usuário de quem clicou, autor = ele). Agora, fora do servidor (`env.su`), desmarcar é
   recusado; no `create`, o `False` explícito não vence a marca do modelo/contexto (já era assim —
   guarda).
   A mesma medida mostrou que o `write` direto do CONTEÚDO (`body`, `subject`, `attachment_ids`) e o
   `unlink` passavam ao largo da trava sem nem desmarcar: ficam recusados também fora do servidor
   (o caminho nativo da edição grava em `sudo` DEPOIS da trava — `mail/controllers/thread.py`,
   `mail_message_update_content`; o apagar em cascata do documento é `sudo` — `mail_thread.unlink`).
2. **`gz.clinica.consulta.action_recompute_is_odontologica` era público**: qualquer interno o chamava
   por `/web/dataset/call_kw` e recalculava todas as consultas. Agora `@api.private`; o `<function>`
   de `data/recompute_data.xml` usa `getattr` (`odoo/tools/convert.py`, `_tag_function`) e continua
   chamando na carga do módulo.

Rodar: --test-tags gz_up_fh2
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools.convert import convert_file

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
REESCRITO = "Triagem concluída — PA 120/80 | SpO2 100%"


def _usuarios(env, prefixo):
    empresa = env.company
    return {
        nome: new_test_user(env, login="%s_%s" % (prefixo, nome),
                            name="%s %s" % (prefixo.upper(), nome.title()),
                            email="%s_%s@exemplo.test" % (prefixo, nome),
                            groups="base.group_user," + grupos,
                            company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
        for nome, grupos in PERFIS.items()}


def _registro_clinico(documento, usuario, texto=TEXTO):
    """O rastro do atendimento (na ficha do paciente ou na consulta), como
    `_gz_registrar_no_paciente` o deixa: `sudo` com o usuário de quem moveu o fluxo (o autor da
    mensagem é ele)."""
    msg = documento.with_user(usuario).sudo().with_context(gz_registro_clinico=True).message_post(
        body=texto, message_type="comment", subtype_xmlid="mail.mt_note")
    return documento.env["mail.message"].browse(msg.id)


# ═══════════════════════════════════════════════════════════════════════════════
# 1. A mensagem clínica não se desmarca (nem se reescreve, nem se apaga) fora do servidor
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh2")
class TestFH2MensagemClinica(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.u = _usuarios(cls.env, "fh2")
        cls.paciente = cls.env["res.partner"].create({"name": "Paciente FH2", "is_paciente": True})
        # A consulta é do médico (a regra `rule_consulta_profissional` só lhe mostra as dele).
        prof = cls.env["hr.employee"].create({
            "name": "Dra. FH2", "is_profissional_saude": True, "tipo_profissional": "medico",
            "user_id": cls.u["medico"].id})
        cls.consulta = cls.env["gz.clinica.consulta"].create({
            "paciente_id": cls.paciente.id, "profissional_id": prof.id,
            "data_hora": fields.Datetime.now() + timedelta(days=1)})

    def _passou(self, fazer, *args):
        """`fazer(*args)` passou? A recusa (`UserError`; `AccessError` também é um) volta `False`.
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

    def test_o_autor_nao_desmarca_a_mensagem_clinica(self):
        for quem, usuario in self.u.items():
            msg = _registro_clinico(self.paciente, usuario)
            self.assertTrue(msg.gz_clinico)
            with self.subTest(quem=quem):
                self.assertFalse(self._passou(msg.with_user(usuario).write, {"gz_clinico": False}),
                                 "o autor desmarcou a mensagem clínica")
                self.assertTrue(msg.gz_clinico)

    def test_desmarcar_e_editar_pelo_chatter_continua_recusado(self):
        """O efeito: depois de desmarcar, o lápis do chatter reescrevia o registro. Desmarcar (se
        passar) e editar pelo caminho nativo (`_message_update_content`, o que a rota
        `/mail/message/update_content` chama) no MESMO passo — a edição tem de ser recusada."""
        for quem, usuario in self.u.items():
            msg = _registro_clinico(self.paciente, usuario)
            paciente = self.paciente.with_user(usuario)
            with self.subTest(quem=quem):
                editou = False
                with self.env.cr.savepoint() as ponto:
                    try:
                        msg.with_user(usuario).write({"gz_clinico": False})
                        self.env.flush_all()
                    except UserError:
                        pass
                    try:
                        paciente._message_update_content(msg.sudo(), body=REESCRITO)
                        self.env.flush_all()
                        editou = True
                    except UserError:
                        pass
                    ponto.rollback()
                self.env.invalidate_all()
                self.assertFalse(editou, "o registro clínico foi reescrito pelo chatter")
                self.assertIn("SpO2 50%", str(msg.body))

    def test_o_conteudo_nao_se_reescreve_nem_se_apaga_por_fora(self):
        """Sem nem desmarcar: o `write` direto do conteúdo e o `unlink` não passam pela trava do
        chatter. Quem alcança (`mail.message._check_access`): o autor grava; quem grava o documento
        grava e apaga. Na ficha do paciente o `account` recusa por acaso o `body` e o `unlink`
        (`account/models/mail_message.py`, `_except_audit_log` procura lançamentos, e o perfil da
        clínica não lê `account.move`); na mensagem da CONSULTA (modelo fora da trilha do
        `account`) nada recusava."""
        for onde, documento in (("ficha", self.paciente), ("consulta", self.consulta)):
            for quem, usuario in self.u.items():
                msg = _registro_clinico(documento, usuario)
                self.assertTrue(msg.gz_clinico)
                forjado = msg.with_user(usuario)
                for op, fazer, args in (
                        ("body", forjado.write, ({"body": REESCRITO},)),
                        ("subject", forjado.write, ({"subject": "Sem triagem"},)),
                        ("attachment_ids", forjado.write, ({"attachment_ids": [(5, 0, 0)]},)),
                        ("unlink", forjado.unlink, ())):
                    with self.subTest(onde=onde, quem=quem, op=op):
                        self.assertFalse(self._passou(fazer, *args),
                                         "o registro clínico mudou por fora do chatter")
                        self.assertTrue(msg.exists())
                        self.assertIn("SpO2 50%", str(msg.body))

    def test_o_falso_explicito_no_create_nao_vence_a_marca(self):
        """Guarda (já era assim na `h1`): criar com `gz_clinico=False` num modelo clínico ou com o
        contexto do atendimento continua nascendo marcado."""
        Msg = self.env["mail.message"].with_user(self.u["medico"])
        do_modelo = Msg.create({"model": "gz.clinica.consulta", "res_id": self.consulta.id,
                                "message_type": "comment", "body": "Consulta", "gz_clinico": False})
        do_contexto = self.env["mail.message"].with_user(self.u["recepcao"]).with_context(
            gz_registro_clinico=True).create({
                "model": "res.partner", "res_id": self.paciente.id, "message_type": "comment",
                "body": TEXTO, "gz_clinico": False})
        self.assertTrue(do_modelo.gz_clinico)
        self.assertTrue(do_contexto.gz_clinico)

    def test_o_servidor_e_o_recado_comum_continuam(self):
        """Guarda: o recado comum segue editável pelo autor (por fora e pelo chatter); o servidor
        (`sudo`) ainda grava a marca e reescreve/apaga (correção de dado, a cascata do documento);
        a mensagem clínica nasce marcada."""
        recepcao = self.u["recepcao"]
        recado = self.paciente.with_user(recepcao).message_post(
            body="Paciente pediu para ligar", message_type="comment")
        recado = self.env["mail.message"].browse(recado.id)
        self.assertFalse(recado.gz_clinico)
        recado.with_user(recepcao).write({"subject": "Retorno"})
        self.assertEqual(recado.subject, "Retorno")
        self.paciente.with_user(recepcao)._message_update_content(recado.sudo(), body="Ligar 16h")
        self.assertIn("16h", str(recado.body))
        nota = self.consulta.with_user(self.u["medico"]).message_post(
            body="Recado na consulta", message_type="comment")
        nota = self.env["mail.message"].browse(nota.id)
        self.assertTrue(nota.gz_clinico, "modelo clínico: nasce marcada")

        msg = _registro_clinico(self.paciente, recepcao)
        self.assertTrue(msg.gz_clinico)
        msg.sudo().write({"gz_clinico": False})
        self.assertFalse(msg.gz_clinico, "o servidor desmarca (correção de dado, no shell)")
        msg.sudo().write({"gz_clinico": True, "subject": "Corrigido pelo servidor"})
        self.assertTrue(msg.gz_clinico)
        do_consulta = _registro_clinico(self.consulta, self.u["medico"])
        do_consulta.sudo().write({"body": REESCRITO})
        self.assertIn("SpO2 100%", str(do_consulta.body))
        do_consulta.sudo().unlink()
        self.assertFalse(do_consulta.exists())


# ═══════════════════════════════════════════════════════════════════════════════
# Pela RPC de verdade: desmarcar e, depois, editar pela rota do chatter
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh2")
class TestFH2PelaRotaDoCliente(HttpCase):

    def _rpc(self, usuario, rota, params):
        self.env.flush_all()
        self.env.invalidate_all()       # a requisição usa o cache da transação do teste
        self.authenticate(usuario.login, usuario.login)
        resposta = self.opener.post("%s%s" % (self.base_url(), rota), json={
            "id": 0, "jsonrpc": "2.0", "method": "call", "params": params})
        resposta.raise_for_status()
        dados = resposta.json()
        return dados.get("result"), (dados.get("error") or {}).get("data")

    def test_recepcao_medico_e_admin_pela_rpc(self):
        usuarios = _usuarios(self.env, "fh2rpc")
        paciente = self.env["res.partner"].create({"name": "Paciente RPC FH2", "is_paciente": True})
        empresa = self.env.company
        falhas = []
        for quem in ("recepcao", "medico", "admin"):
            usuario = usuarios[quem]
            msg = _registro_clinico(paciente, usuario)
            _res, erro = self._rpc(usuario, "/web/dataset/call_kw/mail.message/write", {
                "model": "mail.message", "method": "write",
                "args": [msg.ids, {"gz_clinico": False}],
                "kwargs": {"context": {"allowed_company_ids": empresa.ids}}})
            if not erro:
                falhas.append("%s desmarcou pela RPC" % quem)
            _res, erro = self._rpc(usuario, "/mail/message/update_content", {
                "message_id": msg.id, "update_data": {"body": REESCRITO}})
            if not erro:
                falhas.append("%s reescreveu pelo chatter" % quem)
            self.env.invalidate_all()
            if "SpO2 50%" not in str(msg.body) or not msg.gz_clinico:
                falhas.append("%s: registro mudou (%s, gz_clinico=%s)" % (quem, msg.body, msg.gz_clinico))
        # O médico, autor da mensagem da consulta dele, grava o corpo direto pela RPC.
        prof = self.env["hr.employee"].create({
            "name": "Dra. RPC FH2", "is_profissional_saude": True, "tipo_profissional": "medico",
            "user_id": usuarios["medico"].id})
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id, "profissional_id": prof.id,
            "data_hora": fields.Datetime.now() + timedelta(days=1)})
        msg = _registro_clinico(consulta, usuarios["medico"])
        _res, erro = self._rpc(usuarios["medico"], "/web/dataset/call_kw/mail.message/write", {
            "model": "mail.message", "method": "write", "args": [msg.ids, {"body": REESCRITO}],
            "kwargs": {"context": {"allowed_company_ids": empresa.ids}}})
        self.env.invalidate_all()
        if not erro or "SpO2 50%" not in str(msg.body):
            falhas.append("medico reescreveu a mensagem da consulta pela RPC (%s)" % msg.body)
        self.assertFalse(falhas, "\n".join(falhas))


# ═══════════════════════════════════════════════════════════════════════════════
# 2. action_recompute_is_odontologica: privado por RPC, a carga do módulo continua chamando
# ═══════════════════════════════════════════════════════════════════════════════
def _consulta_odontologica(env):
    dentista = env["hr.employee"].create({
        "name": "Dra. Dentista FH2", "is_profissional_saude": True, "tipo_profissional": "dentista"})
    paciente = env["res.partner"].create({"name": "Paciente Odonto FH2", "is_paciente": True})
    consulta = env["gz.clinica.consulta"].create({
        "paciente_id": paciente.id, "profissional_id": dentista.id,
        "data_hora": fields.Datetime.now() + timedelta(days=2)})
    env.flush_all()
    assert consulta.is_odontologica
    # o valor errado no banco (o NULL de quando o campo nasceu): só o recálculo o conserta
    env.cr.execute("UPDATE gz_clinica_consulta SET is_odontologica = false WHERE id = %s",
                   [consulta.id])
    env.invalidate_all()
    return consulta


def _no_banco(env, consulta):
    env.flush_all()
    env.cr.execute("SELECT is_odontologica FROM gz_clinica_consulta WHERE id = %s", [consulta.id])
    return env.cr.fetchone()[0]


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh2")
class TestFH2RecomputePrivado(HttpCase):

    def test_interno_nao_recalcula_por_rpc(self):
        empresa = self.env.company
        consulta = _consulta_odontologica(self.env)
        falhas = []
        for quem in ("recepcao", "admin"):
            usuario = new_test_user(self.env, login="fh2_rec_%s" % quem,
                                    groups="base.group_user," + PERFIS[quem],
                                    company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
            self.env.flush_all()
            self.authenticate(usuario.login, usuario.login)
            resposta = self.opener.post(
                "%s/web/dataset/call_kw/gz.clinica.consulta/action_recompute_is_odontologica"
                % self.base_url(), json={
                    "id": 0, "jsonrpc": "2.0", "method": "call",
                    "params": {"model": "gz.clinica.consulta",
                               "method": "action_recompute_is_odontologica", "args": [[]],
                               "kwargs": {"context": {"allowed_company_ids": empresa.ids}}}})
            erro = (resposta.json().get("error") or {}).get("data") or {}
            if "cannot be called remotely" not in (erro.get("message") or ""):
                falhas.append("%s chamou o recálculo: %r" % (quem, erro or resposta.json()))
        self.assertFalse(falhas, "\n".join(falhas))
        self.assertFalse(_no_banco(self.env, consulta), "nenhum recálculo saiu da RPC")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh2")
class TestFH2RecomputeNaCarga(TransactionCase):

    def test_a_carga_do_modulo_continua_recalculando(self):
        """Guarda: o `<function>` de `data/recompute_data.xml` — o que o `-u gz_clinica` roda."""
        consulta = _consulta_odontologica(self.env)
        self.assertFalse(_no_banco(self.env, consulta))
        convert_file(self.env, "gz_clinica", "data/recompute_data.xml", {}, mode="update")
        self.assertTrue(_no_banco(self.env, consulta), "a carga do módulo recalculou")
