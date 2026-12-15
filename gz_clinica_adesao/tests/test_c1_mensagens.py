# -*- coding: utf-8 -*-
"""Onda c1 (FC3, 17/10/2026): mensagens e WhatsApp — auditoria funcional da entrega 1710b
(`/tmp/claude-0/conselho_adesao/auditoria_funcional_1710b.md`; roteiros `aud_func/s11.py`,
`s12_13.py` e `falso_evolution.py` — "fora do ar" = 500 Connection Closed, "sem WhatsApp" = 400
`exists: false`).

* A3 — WhatsApp fora do ar (S13): o "recebido" (com o link de assinatura) falhava em ~80 min, virava
  "não entregue", a tarefa "Ligar" levava o JSON do provedor, ninguém sabia que o WhatsApp tinha
  caído e nada era reenviado quando ele voltava; a secretária não tinha "Reenviar" no Odoo.
* M1 — pedido parado nunca termina (S11: 95 dias, o CPF preso).
* M7 — CRM: termo recusado/vencido em "Em conferência"; encerrado sem motivo de perda.
* M10 — "tente de novo" quando não adianta: a falha de número sem WhatsApp só virava final depois
  de 4 tentativas, com o texto técnico na tarefa.
* B1 — `aviso_falhou` não saía com uma mensagem entregue depois, e o resumo listava pedido encerrado.
* B2 — "Termo parado" = 0 dias listava todos os "aguardando" no resumo ("há 0 dia(s)").
* B3 — `resp_ligar` existia e nunca era disparado.
* B6 — "responde por aqui" × o rodapé "Não responda".

Vermelhos (falham em `c1_base`): todos os `test_*` desta classe, menos os marcados "Guarda".
O WhatsApp é SEMPRE simulado (`patch` de `send_text_safe`, que a fila importa dentro da função).
"""
import importlib.util
import pathlib
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tests.common import freeze_time
from odoo.tools import mute_logger

from ..models.mensagens import MOMENTOS
from .test_adesao import ENVIO, _Base

FUSO = "America/Sao_Paulo"
FONTE = "gz_clinica_adesao_fila"
LOG_FILA = "odoo.addons.gz_clinica_adesao.models.mensagens"
LOG_CONEXAO = "odoo.addons.whatsapp_mkt.models.wl_conexao"
MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.10.0"
            / "post-40-c1-mensagens.py")
#: o erro como o `send_text_safe` o devolve (`str(exc)[:120]`), com o Evolution falso da auditoria
ERRO_FORA_DO_AR = (
    'Evolution API recusou o envio (500): {"status": 500, "error": "Internal Server Error", '
    '"response": {"message": "Connection Closed"}}')[:120]
ERRO_SEM_WHATSAPP = (
    'Evolution API recusou o envio (400): {"status": 400, "error": "Bad Request", "response": '
    '{"message": [{"exists": false, "jid": "554899887766@s.whatsapp.net", "number": '
    '"554899887766"}]}}')[:120]
FORA = {"status": "failed", "error": ERRO_FORA_DO_AR}
SEM_WHATSAPP = {"status": "failed", "error": ERRO_SEM_WHATSAPP}
AVISO_ADMIN = "WhatsApp da clínica desconectado"
TEXTO_EM_APROVACAO_ANTIGO = (
    "{nome}, o seu {tipo_pedido} nº *{pedido}* foi enviado para aprovação.\n"
    "A equipe da {unidade} confere {prazo} e responde por aqui. Até a aprovação, o "
    "convênio ainda não vale para agendar.\n"
    "{faltam_frase}\n"
    "Acompanhe pelo link:\n"
    "{link_pedido}")


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_adesao_fc3_post_40", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc3")
class TestC1Mensagens(TransactionCase, _Base):
    """Testes da tarefa FC3 (onda c1)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        self.unidade.write({"gz_adesao_nome_unidade": "Convsul Unidade FC3",
                            "gz_adesao_whatsapp_recepcao": "48 99111-2222"})
        self.outra = self.env["res.company"].create({"name": "Unidade Vizinha FC3"})
        self.outra.partner_id.tz = FUSO
        self.resp = new_test_user(self.env, login="fc3_resp", groups="base.group_user",
                                  company_id=self.unidade.id,
                                  company_ids=[(6, 0, [self.unidade.id])])
        self.resp.partner_id.phone = "+55 48 98888-1111"
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, self.resp.ids)]
        self.admin = self.env.ref("base.user_admin")
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.Envio = self.env["gz.clinica.adesao.envio"].sudo()
        self.tipo = self.env["gz.contrato.tipo"].create({"name": "Termo FC3", "codigo": "TFC3"})
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.search([("key", "like", "wl.conexao_%")]).unlink()
        self.envios = []
        self.respostas = []
        trava = patch(ENVIO, side_effect=self._falso_envio)
        trava.start()
        self.addCleanup(trava.stop)

    # ── auxiliares ──────────────────────────────────────────────────────
    def _falso_envio(self, env, fone, texto, source="generic", finalidade="geral", **_fw1):
        self.envios.append({"fone": fone, "texto": texto, "fonte": source or ""})
        resposta = self.respostas.pop(0) if self.respostas else "sent"
        if isinstance(resposta, dict):
            return dict(resposta, phone=fone)
        return {"status": resposta, "phone": fone}

    def _pedido(self, estado, termo=False, company=None, cpf="52998224725", **vals):
        """Pedido da unidade; `termo`: True (a assinar), "assinado" ou False (sem termo)."""
        empresa = company or self.unidade
        dados = {"titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
                 "convenio_id": self.convenio.id, "company_id": empresa.id, "cpf": cpf,
                 "tipo": "inclusao", "estado": estado, "celular": "48999887766"}
        dados.update(vals)
        pedido = self.Adesao.create(dados)
        if termo:
            contrato = self.env["gz.contrato"].sudo().create({
                "tipo_id": self.tipo.id, "company_id": empresa.id,
                "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Marina Souza Lima"})]})
            if termo == "assinado":
                contrato.write({"estado": "assinado"})
            pedido.termo_ids = [(4, contrato.id)]
        return pedido

    def _rodar(self):
        self.env["gz.clinica.adesao"]._cron_envios()

    def _ligar(self, pedido):
        return pedido.activity_ids.filtered(lambda a: (a.summary or "").startswith("Ligar"))

    def _aviso_admin(self):
        return self.env["mail.activity"].sudo().search([
            ("res_model", "=", "res.partner"), ("res_id", "=", self.admin.partner_id.id),
            ("summary", "=", AVISO_ADMIN)])

    def _ao_provedor(self):
        return [e for e in self.envios if e["fonte"].startswith(FONTE)]

    # ── A3: WhatsApp fora do ar ─────────────────────────────────────────
    def test_s13_fora_do_ar_nao_perde_a_mensagem_e_ela_sai_quando_volta(self):
        """S13: o provedor fora do ar por horas (500 Connection Closed) não vira "não entregue"
        nem tarefa "Ligar"; a fila marca o WhatsApp como desconectado, avisa o admin UMA vez e,
        quando ele volta, o "recebido" (com o link de assinatura) sai sem ação humana."""
        pedido = self._pedido("aguardando_assinatura", termo=True)
        with freeze_time("2026-10-15 13:00:00"):
            envio = pedido._gz_avisar("recebido")
        horas = ["2026-10-15 13:00:00", "2026-10-15 13:06:00", "2026-10-15 13:22:00",
                 "2026-10-15 14:23:00", "2026-10-15 15:24:00", "2026-10-15 16:25:00"]
        with mute_logger(LOG_FILA, LOG_CONEXAO):
            for hora in horas:
                with freeze_time(hora):
                    self.respostas = [FORA]
                    self._rodar()
        self.assertEqual(envio.estado, "pendente",
                         "WhatsApp da clínica fora não é culpa do número: a mensagem espera")
        self.assertFalse(pedido.aviso_falhou)
        self.assertFalse(self._ligar(pedido))
        self.assertEqual(envio.tentativas_conexao, len(horas))
        self.assertNotIn("{", envio.erro or "", "o motivo em palavras, sem o JSON do provedor")
        self.assertIn("WhatsApp da clínica", envio.erro)
        self.assertTrue(self.env["wl.conexao"]._wl_desconectado(),
                        "duas falhas de conexão seguidas: a fila marca o WhatsApp como desconectado")
        self.assertEqual(len(self._aviso_admin()), 1, "o admin é avisado uma vez só")
        # Voltou: a próxima tentativa sai e a fila retoma; a atividade do admin se fecha.
        with freeze_time("2026-10-15 17:30:00"):
            self.respostas = ["sent"]
            self._rodar()
        self.assertEqual(envio.estado, "enviado")
        self.assertFalse(self.env["wl.conexao"]._wl_desconectado())
        self.assertFalse(self._aviso_admin(), "a atividade do admin se fecha quando volta")
        self.assertTrue(any("/adesao/r/" in e["texto"] for e in self._ao_provedor()[-1:]),
                        "o recebido levou o link pessoal")

    def test_conexao_caiu_pela_evolution_pausa_a_fila_e_retoma_sozinha(self):
        """A Evolution avisa "close": a fila não gasta as tentativas (só uma sonda por rodada), o
        admin recebe UMA atividade (1710c: só depois de 10 minutos de queda — a oscilação
        passageira não abre nenhuma, `test_c2_reauditoria`); "open": as mensagens saem na hora,
        sem ninguém tocar."""
        pedidos = [self._pedido("concluida") for _i in range(3)]
        with freeze_time("2026-10-15 13:00:00"):
            envios = [p._gz_avisar("aprovado") for p in pedidos]
            Conexao = self.env["wl.conexao"]
            with mute_logger(LOG_CONEXAO):
                Conexao._wl_conexao_evento("close", codigo=401)
                Conexao._wl_conexao_evento("close", codigo=401)
            self.assertFalse(self._aviso_admin(), "queda de agora: a fila pausa, sem atividade")
            self.respostas = [FORA]
            with mute_logger(LOG_FILA):
                self._rodar()
        self.assertEqual(len(self._ao_provedor()), 1, "desconectado: uma sonda por rodada")
        self.assertEqual([e.estado for e in envios], ["pendente"] * 3)
        self.assertLessEqual(sum(e.tentativas for e in envios), 1, "nenhuma tentativa se gasta")
        with freeze_time("2026-10-15 13:11:00"):
            self.respostas = [FORA]
            with mute_logger(LOG_FILA):
                self._rodar()
            aviso = self._aviso_admin()
            self.assertEqual(len(aviso), 1, "a queda passou de 10 minutos: uma atividade")
            self.assertIn("QR Code", aviso.note)
        with freeze_time("2026-10-15 13:12:00"):
            with mute_logger(LOG_CONEXAO):
                Conexao._wl_conexao_evento("open")
            self.assertFalse(self._aviso_admin())
            self._rodar()
        self.assertEqual([e.estado for e in envios], ["enviado"] * 3,
                         "ao reconectar, a fila retoma sozinha (inclusive a que esperava +5 min)")

    def test_sonda_que_sai_retoma_sem_o_webhook(self):
        """Sem o "open" da Evolution (o webhook não chegou), a primeira mensagem que sai mostra
        que o WhatsApp voltou: a fila retoma na mesma rodada."""
        a, b = self._pedido("concluida"), self._pedido("concluida")
        ea, eb = a._gz_avisar("aprovado"), b._gz_avisar("aprovado")
        with mute_logger(LOG_CONEXAO):
            self.env["wl.conexao"]._wl_conexao_registrar(False, "teste", origem="envio")
            self._rodar()
        self.assertEqual((ea.estado, eb.estado), ("enviado", "enviado"))
        self.assertFalse(self.env["wl.conexao"]._wl_desconectado())
        self.assertFalse(self._aviso_admin())

    def test_reenviar_mensagens_nao_entregues(self):
        """A3 (c): "Reenviar mensagens não entregues" no pedido — mesma fila, chave nova, só para
        quem pode alterar o pedido; limpa o aviso e fecha as tarefas "Ligar"."""
        pedido = self._pedido("aguardando_assinatura", termo=True)
        recebido = pedido._gz_avisar("recebido")
        lembrete = pedido._gz_avisar("assinar_lembrete", chave="assinar_lembrete:1",
                                     imediato=True)
        for envio in (recebido, lembrete):
            envio._gz_resultado({"status": "sem_destino"})
        self.assertTrue(pedido.aviso_falhou)
        self.assertTrue(self._ligar(pedido))
        secretaria = new_test_user(
            self.env, login="fc3_secretaria", groups="gz_clinica_adesao.group_conferencia",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        de_fora = new_test_user(
            self.env, login="fc3_secretaria_vizinha",
            groups="gz_clinica_adesao.group_conferencia",
            company_id=self.outra.id, company_ids=[(6, 0, self.outra.ids)])
        with self.assertRaises(AccessError):
            pedido.with_user(de_fora).action_gz_reenviar_nao_entregues()
        pedido.with_user(secretaria).action_gz_reenviar_nao_entregues()
        novos = pedido.envio_ids.filtered(lambda e: ":reenvio:" in (e.chave or ""))
        self.assertEqual(len(novos), 1, "as duas levam o link do pedido: vai uma só (a última)")
        self.assertEqual((novos.momento, novos.chave, novos.estado),
                         ("assinar_lembrete", "assinar_lembrete:1:reenvio:1", "pendente"))
        self.assertFalse(pedido.aviso_falhou)
        self.assertFalse(self._ligar(pedido))
        self._rodar()
        self.assertEqual(novos.estado, "enviado")
        self.assertIn("/adesao/r/", self._ao_provedor()[-1]["texto"])

    # ── M10 / A3 (d): o motivo em palavras ──────────────────────────────
    def test_m10_numero_sem_whatsapp_e_final_na_hora_e_em_palavras(self):
        """Número sem WhatsApp (400 `exists: false`): tentar de novo não adianta — "não entregue"
        na primeira tentativa, e a tarefa "Ligar" diz "não tem WhatsApp", sem o JSON."""
        pedido = self._pedido("concluida")
        envio = pedido._gz_avisar("aprovado")
        self.respostas = [SEM_WHATSAPP]
        with mute_logger(LOG_FILA):
            self._rodar()
        self.assertEqual((envio.estado, envio.tentativas), ("falhou", 1))
        self.assertEqual(envio.erro, "Este número não tem WhatsApp.")
        [ligar] = self._ligar(pedido)
        self.assertIn("não tem WhatsApp", ligar.summary)
        for texto in (ligar.summary, ligar.note, pedido.message_ids[:1].body):
            self.assertNotIn("{", texto or "")
            self.assertNotIn("Evolution", texto or "")

    # ── B3: resp_ligar ──────────────────────────────────────────────────
    def test_b3_falha_do_numero_avisa_quem_liga_pelo_whatsapp(self):
        """A falha definitiva que é do NÚMERO manda o "ligar para a família" ao responsável pela
        fila (junto da tarefa); a que não é do número (provedor), não."""
        pedido = self._pedido("concluida")
        envio = pedido._gz_avisar("aprovado")
        envio._gz_resultado({"status": "sem_destino"})
        ligar = pedido.envio_ids.filtered(lambda e: e.momento == "resp_ligar")
        self.assertEqual((ligar.destinatario, ligar.user_id), ("responsavel", self.resp))
        with freeze_time("2026-10-15 14:00:00"):              # 11h locais: dentro da janela
            ligar.proxima_em = datetime(2026, 10, 15, 14, 0)
            self._rodar()
        self.assertEqual(ligar.estado, "enviado")
        [texto] = [e["texto"] for e in self._ao_provedor() if e["fone"] == "+55 48 98888-1111"]
        self.assertIn("Ligar para a família", texto)
        self.assertIn(pedido.name, texto)
        self.assertIn("/odoo/clinica-autoatendimento/%s" % pedido.id, texto)
        # Resolvido antes de sair: o aviso caiu, o WhatsApp à equipe não vale mais.
        outro = self._pedido("concluida")
        outro._gz_avisar("aprovado")._gz_resultado({"status": "sem_destino"})
        pendente = outro.envio_ids.filtered(lambda e: e.momento == "resp_ligar")
        outro.action_gz_aviso_resolvido()
        self.assertFalse(pendente._gz_ainda_vale())

    # ── B1: o aviso sai com uma entrega depois; o resumo não lista encerrado ──
    def test_b1_mensagem_entregue_depois_tira_o_aviso(self):
        """S13b: o reenvio (aqui, um "assinar" novo) sai — o pedido deixa de ter "Aviso não
        entregue" e as tarefas "Ligar" se fecham, com a linha no chatter."""
        pedido = self._pedido("aguardando_assinatura", termo=True)
        pedido._gz_avisar("recebido")._gz_resultado({"status": "sem_destino"})
        self.assertTrue(pedido.aviso_falhou)
        self.assertTrue(self._ligar(pedido))
        novo = pedido._gz_avisar("assinar", chave="assinar:2")
        self._rodar()
        self.assertEqual(novo.estado, "enviado")
        self.assertFalse(pedido.aviso_falhou, "uma mensagem entregue DEPOIS mostra que chega")
        self.assertFalse(self._ligar(pedido))
        self.assertIn("Aviso não entregue resolvido", pedido.message_ids[0].body)

    def test_b1_resumo_nao_lista_pedido_encerrado(self):
        """O resumo diário pedia, todo dia, para ligar para a família de pedido ENCERRADO."""
        agora = datetime(2026, 10, 15, 11, 10)
        encerrado = self._pedido("cancelada", aviso_falhou=True, enviada_em=agora)
        aprovado = self._pedido("concluida", aviso_falhou=True, enviada_em=agora)
        dados = self.Adesao._gz_resumo_diario_dados(self.unidade, agora)
        falhou = {s["chave"]: [i["pedido"] for i in s["itens"]] for s in dados["secoes"]}["falhou"]
        self.assertNotIn(encerrado.name, falhou)
        self.assertIn(aprovado.name, falhou, "Guarda: o aprovado sem o aviso de aprovação, sim")

    # ── B2: 0 dias = sem a seção ────────────────────────────────────────
    def test_b2_termo_parado_zero_dias_some_do_resumo(self):
        agora = datetime(2026, 10, 15, 11, 10)
        self._pedido("aguardando_assinatura", termo=True, enviada_em=agora - timedelta(hours=1),
                     primeiro_envio_em=agora - timedelta(hours=1))
        self.unidade.gz_adesao_parado_dias = 0
        dados = self.Adesao._gz_resumo_diario_dados(self.unidade, agora)
        self.assertNotIn("parado", [s["chave"] for s in dados["secoes"]],
                         "0 desliga o aviso de termo parado: não lista todos os aguardando")
        self.unidade.gz_adesao_parado_dias = 3
        self.assertNotIn("parado", [s["chave"] for s in self.Adesao._gz_resumo_diario_dados(
            self.unidade, agora)["secoes"]], "Guarda: enviado há 1 h não está parado")

    # ── B6 ──────────────────────────────────────────────────────────────
    def test_b6_avisa_por_aqui_e_a_migracao_troca_so_o_padrao(self):
        """"responde por aqui" contradizia o rodapé "Não responda". A migração troca só o texto
        gravado que ainda é o padrão antigo."""
        texto = MOMENTOS["em_aprovacao"]["texto"]
        self.assertIn("avisa por aqui", texto)
        self.assertNotIn("responde por aqui", texto)
        Mensagem = self.env["gz.clinica.adesao.mensagem"].sudo()
        (self.unidade | self.outra)._gz_adesao_mensagens_garantir()
        padrao = Mensagem.search([("company_id", "=", self.unidade.id),
                                  ("momento", "=", "em_aprovacao")])
        propria = Mensagem.search([("company_id", "=", self.outra.id),
                                   ("momento", "=", "em_aprovacao")])
        self.env.cr.execute("UPDATE gz_clinica_adesao_mensagem SET texto_whatsapp = %s WHERE id = %s",
                            (TEXTO_EM_APROVACAO_ANTIGO, padrao.id))
        editado = TEXTO_EM_APROVACAO_ANTIGO.replace("Até a aprovação", "Até lá")
        self.env.cr.execute("UPDATE gz_clinica_adesao_mensagem SET texto_whatsapp = %s WHERE id = %s",
                            (editado, propria.id))
        self.env.invalidate_all()
        with mute_logger("odoo.addons.gz_clinica_adesao.migracao"):
            _migracao().migrate(self.env.cr, "19.0.5.9.0")
        self.env.invalidate_all()
        self.assertEqual(padrao.texto_whatsapp, texto)
        self.assertEqual(propria.texto_whatsapp, editado, "o texto que a unidade editou fica")

    # ── M1: encerra sozinho ─────────────────────────────────────────────
    def test_m1_parado_sem_assinatura_encerra_sozinho_e_libera_o_cpf(self):
        """S11: 40, 65, 95 dias e nada se encerrava. Agora: 30 dias (por unidade; 0 = nunca) →
        encerrado pelo caminho de sempre, o associado recebe "o prazo terminou; refaça quando
        quiser", o CPF fica livre e o lead fica perdido por "não assinou o termo"."""
        self.assertEqual(self.unidade.gz_adesao_encerrar_dias, 30, "padrão do dono: 30 dias")
        agora = datetime(2026, 10, 15, 13, 0)
        velho = agora - timedelta(days=31)
        parado = self._pedido("aguardando_assinatura", termo=True, cpf="11144477735",
                              enviada_em=velho, primeiro_envio_em=velho)
        recusado = self._pedido("pendente", termo=False, cpf="22255588846", enviada_em=velho,
                                primeiro_envio_em=velho, termo_alerta="recusado")
        recente = self._pedido("aguardando_assinatura", termo=True, cpf="33366699957",
                               enviada_em=agora - timedelta(days=29))
        conferencia = self._pedido("pendente", termo="assinado", cpf="44477700068",
                                   enviada_em=velho, primeiro_envio_em=velho)
        alterado = self._pedido("aguardando_assinatura", termo=True, cpf="55588811179",
                                enviada_em=velho, alterada_em=agora - timedelta(days=2))
        reenviado = self._pedido("aguardando_assinatura", termo=True, cpf="77700033391",
                                 enviada_em=velho)
        with freeze_time(agora - timedelta(days=1)):
            reenviado._gz_avisar("assinar", chave="assinar:parados:1")   # a equipe reenviou ontem
        nunca = self._pedido("aguardando_assinatura", termo=True, company=self.outra,
                             cpf="66699922280", enviada_em=agora - timedelta(days=95))
        self.outra.gz_adesao_encerrar_dias = 0
        for pedido in (parado, recusado):
            pedido._gz_crm_sincronizar()
        with freeze_time(agora):
            self.assertEqual(self.Adesao._cron_encerrar_sem_assinatura(), 2)
        self.assertEqual((parado.estado, recusado.estado), ("cancelada", "cancelada"))
        for pedido in (recente, conferencia, alterado, reenviado, nunca):
            self.assertNotEqual(pedido.estado, "cancelada", pedido.cpf)
        self.assertFalse(self.Adesao._gz_em_curso(cpf="11144477735"), "o CPF fica livre")
        self.assertIn("o prazo para assinar o termo terminou", parado.motivo_pendencia)
        aviso = parado.envio_ids.filtered(lambda e: e.momento == "cancelado")
        self.assertEqual(len(aviso), 1, "pelo caminho do encerramento, com o momento \"cancelado\"")
        texto = parado._gz_mensagem_texto("cancelado", {"motivo": aviso.contexto["motivo"]})
        self.assertIn("o prazo para assinar o termo terminou (30 dias sem assinatura)", texto)
        self.assertIn("refazer o pedido pela página", texto)
        self.assertIn("/adesao/coop-auto", texto)
        self.assertIn("Não responda", texto, "mensagem do processo: com o rodapé da unidade")
        self.assertFalse(parado.lead_id.active)
        self.assertEqual(parado.lead_id.lost_reason_id,
                         self.env.ref("gz_clinica_adesao.crm_perda_assinatura"))
        # A mensagem sai (é resposta a um fato, sem janela); se não chegasse, ninguém liga.
        aviso_recusado = recusado.envio_ids.filtered(lambda e: e.momento == "cancelado")
        self.respostas = ["sent", "sent"]
        with freeze_time("2026-10-15 14:00:00"):
            aviso_recusado._gz_resultado({"status": "sem_destino"})
            self._rodar()
        self.assertEqual(aviso.estado, "enviado")
        self.assertEqual(aviso_recusado.estado, "falhou")
        self.assertFalse(recusado.aviso_falhou, "pedido que se encerrou sozinho: ninguém liga")
        self.assertFalse(self._ligar(recusado))
        self.assertFalse(recusado.envio_ids.filtered(lambda e: e.momento == "resp_ligar"))

    # ── M7: CRM ─────────────────────────────────────────────────────────
    def test_m7_crm_assinatura_e_motivo_de_perda(self):
        """Termo recusado/vencido (ou termo novo a assinar) na conferência = estágio "Assinatura";
        encerrado = perdido com motivo."""
        assinatura = self.env.ref("crm.stage_lead3")
        recusado = self._pedido("pendente", termo=False, termo_alerta="recusado",
                                enviada_em=datetime(2026, 10, 14, 13, 0))
        recusado._gz_crm_sincronizar()
        self.assertEqual(recusado.lead_id.stage_id, assinatura)
        termo_novo = self._pedido("pendente", termo=True, enviada_em=datetime(2026, 10, 14, 13, 0))
        self.assertEqual(termo_novo._gz_crm_etapa(), "assinatura")
        na_conferencia = self._pedido("pendente", termo="assinado",
                                      enviada_em=datetime(2026, 10, 14, 13, 0))
        self.assertEqual(na_conferencia._gz_crm_etapa(), "conferencia", "Guarda")
        # Encerrados: o motivo de perda.
        parou = self._pedido("identificada")
        for pedido in (parou, na_conferencia):
            pedido._gz_crm_sincronizar()
        for pedido in (parou, na_conferencia, recusado):
            pedido.write({"estado": "cancelada", "motivo_pendencia": "teste"})
        motivos = {p: p.lead_id.lost_reason_id for p in (parou, na_conferencia, recusado)}
        self.assertEqual(motivos[parou], self.env.ref("gz_clinica_adesao.crm_perda_preenchimento"))
        self.assertEqual(motivos[na_conferencia], self.env.ref("gz_clinica_adesao.crm_perda_equipe"))
        self.assertEqual(motivos[recusado], self.env.ref("gz_clinica_adesao.crm_perda_assinatura"))
        for pedido in (parou, na_conferencia, recusado):
            self.assertFalse(pedido.lead_id.active)
            self.assertEqual(pedido.lead_id.probability, 0)
