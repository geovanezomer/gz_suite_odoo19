# -*- coding: utf-8 -*-
"""Rotinas do autoatendimento: lembretes de assinatura e de documentos, conferência atrasada,
resumo diário na hora local e opt-out em processo (decisao_admin §3: A10, F8, D4'; decisão 9).
Dona: AD2R (onda a2).

Cada vermelho falha contra a onda a1 (tag `adesao_w1`), em que:
* não havia lembrete de assinatura do autoatendimento (o do `gz_sign` pula os termos do pedido,
  que não têm `link_enviado_em`) nem de documentos "para depois" (A10);
* a conferência atrasada só subia o tom UMA vez (`_cron_prazo`, `escalada_em`) e ninguém via os
  atrasados no dia seguinte (F8); não havia resumo diário;
* o opt-out de quem tem pedido aberto não avisava ninguém: as mensagens do processo continuam
  (D4), e a família precisa ser consultada (D4').

O WhatsApp é SEMPRE simulado (`patch` de `send_text_safe`, que o código importa dentro da
função). As rotinas são chamadas direto: `_cron_lembretes`, `_cron_resumo_diario` e a fila
(`_cron_envios`). As horas são UTC; a unidade A fica em Brasília (UTC-3) e a B no Acre (UTC-5).
"""
from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tests.common import freeze_time

from ..models.mensagens import FINALIDADE_PROCESSO, RODAPE_PROCESSO
from .test_adesao import ENVIO, _Base

FUSO_A = "America/Sao_Paulo"
FUSO_B = "America/Rio_Branco"
#: o `source` das mensagens que saem pela fila: "<FONTE>_<momento>"
FONTE = "gz_clinica_adesao_fila"
AVISO_OPTOUT = ("O número pediu para sair: as mensagens do pedido continuam; confirme com a "
                "família")
PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAwS2OUAAAAABJ"
       "RU5ErkJggg==")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2r")
class TestRotinas(TransactionCase, _Base):
    """Testes da tarefa AD2R."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.partner_id.tz = FUSO_A
        self.unidade.write({"gz_adesao_nome_unidade": "Convsul Unidade A",
                            "gz_adesao_whatsapp_recepcao": "48 99111-2222"})
        self.outra = self.env["res.company"].create({
            "name": "Unidade B", "phone": "(68) 3222-0000",
            "gz_adesao_nome_unidade": "Convsul Unidade B"})
        self.outra.partner_id.tz = FUSO_B
        self.resp_a = self._responsavel("ad2r_resp_a", self.unidade, "+55 48 98888-1111")
        self.resp_b = self._responsavel("ad2r_resp_b", self.outra, "+55 68 98888-2222")
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.Envio = self.env["gz.clinica.adesao.envio"].sudo()
        self.tipo = self.env["gz.contrato.tipo"].create({"name": "Termo AD2R", "codigo": "TAD2R"})
        self.envios = []
        trava = patch(ENVIO, side_effect=self._falso_envio)
        trava.start()
        self.addCleanup(trava.stop)

    # ── auxiliares ──────────────────────────────────────────────────────
    def _responsavel(self, login, empresa, celular):
        usuario = new_test_user(self.env, login=login, groups="base.group_user",
                                email="%s@teste.com" % login, company_id=empresa.id,
                                company_ids=[(6, 0, [empresa.id])])
        usuario.partner_id.phone = celular
        empresa.gz_adesao_responsavel_ids = [(4, usuario.id)]
        return usuario

    def _falso_envio(self, env, fone, texto, source="generic", finalidade="geral", **_fw1):
        self.envios.append({"fone": fone, "texto": texto, "fonte": source or "",
                            "finalidade": finalidade})
        return {"status": "sent", "phone": fone}

    def _pedido(self, estado, company=None, termo=True, tipo="inclusao", enviado=None, **vals):
        """Pedido da unidade; `termo`: True (a assinar), "assinado" ou False (sem termo)."""
        empresa = company or self.unidade
        dados = {"titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
                 "convenio_id": self.convenio.id, "company_id": empresa.id,
                 "cpf": "52998224725", "tipo": tipo, "estado": estado, "celular": "48999887766",
                 "primeiro_envio_em": enviado, "enviada_em": enviado}
        dados.update(vals)
        pedido = self.Adesao.create(dados)
        if termo:
            contrato = self.env["gz.contrato"].sudo().create({
                "tipo_id": self.tipo.id, "company_id": empresa.id,
                "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Marina Souza Lima"})]})
            if termo == "assinado":
                contrato.write({"estado": "assinado"})     # antes de ligar ao pedido
            pedido.termo_ids = [(4, contrato.id)]
        return pedido

    def _rodar(self):
        """A rotina dos lembretes e, em seguida, a fila (que é quem envia)."""
        self.Adesao._cron_lembretes()
        self.Adesao._cron_envios()

    def _textos(self, momento, pedido=None):
        """Os WhatsApps que saíram pela fila neste momento (deste pedido, se dado)."""
        return [e for e in self.envios if e["fonte"] == "%s_%s" % (FONTE, momento)
                and (pedido is None or "*%s*" % pedido.name in e["texto"])]

    def _do_momento(self, pedido, momento):
        return pedido.envio_ids.filtered(lambda e, m=momento: e.momento == m)

    def _resumos(self, empresa):
        return self.env["mail.mail"].sudo().search(
            [("model", "=", "res.company"), ("res_id", "=", empresa.id)], order="id")

    def _secoes(self, empresa, agora):
        dados = self.Adesao._gz_resumo_diario_dados(empresa, agora)
        return {s["chave"]: [i["pedido"] for i in s["itens"]] for s in dados["secoes"]}

    def _atividades(self, pedido, usuario=None):
        return pedido.activity_ids.filtered(
            lambda a: a.summary == AVISO_OPTOUT and (usuario is None or a.user_id == usuario))

    # ── vermelhos ───────────────────────────────────────────────────────
    def test_lembrete_assinatura_no_intervalo_e_maximo(self):
        self.unidade.gz_adesao_lembretes_assinatura_max = 2
        self.outra.write({"gz_adesao_lembrete_assinatura_horas": 6,
                          "gz_adesao_lembretes_assinatura_max": 1})
        t0 = datetime(2026, 10, 13, 13, 0)                    # terça, 10h em Brasília
        with freeze_time(t0):
            pedido = self._pedido("aguardando_assinatura", enviado=t0)
            misto = self._pedido("pendente", enviado=t0)       # na conferência, com termo a assinar
            sem_termo = self._pedido("aguardando_assinatura", enviado=t0, termo=False)
            assinado = self._pedido("aguardando_assinatura", enviado=t0, termo="assinado")
            vizinho = self._pedido("aguardando_assinatura", company=self.outra, enviado=t0)
            self._rodar()
        self.assertFalse(self._textos("assinar_lembrete"))

        # Unidade B: 6 h, no máximo 1 — vale a configuração DA unidade.
        with freeze_time(t0 + timedelta(hours=6, minutes=5)):  # 11h05 no Acre
            self._rodar()
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete", vizinho)), 1)
        self.assertFalse(self._textos("assinar_lembrete", pedido), "a unidade A lembra em 24 h")
        with freeze_time(t0 + timedelta(hours=23)):
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete")), 1)

        # 24 h depois do envio: um lembrete a quem tem termo a assinar (inclusive o caso misto).
        with freeze_time(t0 + timedelta(hours=24, minutes=5)):
            self._rodar()
            self._rodar()
        for rec in (pedido, misto):
            textos = self._textos("assinar_lembrete", rec)
            self.assertEqual(len(textos), 1, "um por intervalo, mesmo com a rotina rodando 2 vezes")
            self.assertEqual(textos[0]["finalidade"], FINALIDADE_PROCESSO)
            self.assertIn("/adesao/r/%s/" % rec.id, textos[0]["texto"])
            self.assertIn(RODAPE_PROCESSO, textos[0]["texto"])
            self.assertEqual(rec.assinatura_lembretes, 1)
            self.assertEqual(self._do_momento(rec, "assinar_lembrete").chave, "assinar_lembrete:1")
        self.assertFalse(self._textos("assinar_lembrete", sem_termo))
        self.assertFalse(self._textos("assinar_lembrete", assinado), "termo assinado não se lembra")
        self.assertFalse(self._do_momento(assinado, "assinar_lembrete"))

        # O intervalo conta do ÚLTIMO lembrete; o máximo da unidade encerra.
        with freeze_time(t0 + timedelta(hours=47)):
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete", pedido)), 1)
        with freeze_time(t0 + timedelta(hours=48, minutes=10)):
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete", pedido)), 2)
        self.assertEqual(len(self._textos("assinar_lembrete", misto)), 2)
        with freeze_time(t0 + timedelta(hours=96)):
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete", pedido)), 2, "máximo de 2")
        self.assertEqual(pedido.assinatura_lembretes, 2)
        self.assertEqual(len(self._textos("assinar_lembrete", vizinho)), 1, "máximo de 1 na B")

        # Um reenvio do termo ("assinar") conta como o último contato: o lembrete espera.
        with freeze_time(t0 + timedelta(hours=96)):
            novo = self._pedido("aguardando_assinatura", enviado=t0)
            novo._gz_avisar("assinar", chave="assinar:reenvio")
            self.Adesao._cron_envios()
            self._rodar()
        self.assertFalse(self._textos("assinar_lembrete", novo))
        with freeze_time(t0 + timedelta(hours=120, minutes=5)):
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete", novo)), 1)

        # 0 desliga.
        self.unidade.gz_adesao_lembrete_assinatura_horas = 0
        with freeze_time(t0 + timedelta(hours=100)):
            desligado = self._pedido("aguardando_assinatura", enviado=t0)
        with freeze_time(t0 + timedelta(hours=150)):
            self._rodar()
        self.assertFalse(self._textos("assinar_lembrete", desligado))

    def test_lembrete_respeita_janela_local(self):
        t0 = datetime(2026, 10, 14, 23, 0)                    # quarta: 20h em Brasília
        with freeze_time(t0):
            pa = self._pedido("aguardando_assinatura", enviado=t0)
            pb = self._pedido("aguardando_assinatura", company=self.outra, enviado=t0)
        self.env.user.tz = "Asia/Tokyo"                       # o fuso de quem roda não manda
        with freeze_time("2026-10-15 23:30:00"):              # 20h30 em Brasília, 18h30 no Acre
            self._rodar()
            lembrete = self._do_momento(pa, "assinar_lembrete")
            self.assertEqual(lembrete.estado, "pendente")
            self.assertEqual(lembrete.proxima_em, datetime(2026, 10, 16, 11, 0),
                             "8h locais do dia seguinte, em UTC")
            self.assertFalse(self._textos("assinar_lembrete", pa))
            self.assertEqual(len(self._textos("assinar_lembrete", pb)), 1, "no Acre, dentro da janela")
        with freeze_time("2026-10-16 03:00:00"):              # a rotina roda de madrugada
            self._rodar()
        self.assertEqual(len(self._do_momento(pa, "assinar_lembrete")), 1, "sem duplicar na espera")
        with freeze_time("2026-10-16 10:59:00"):
            self._rodar()
        self.assertFalse(self._textos("assinar_lembrete", pa))
        with freeze_time("2026-10-16 11:00:00"):
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete", pa)), 1)
        self.assertEqual(lembrete.estado, "enviado")
        self.assertEqual(pa.assinatura_lembretes, 1)
        # O próximo conta de quando o lembrete SAIU (8h), e não de quando foi registrado (20h30).
        with freeze_time("2026-10-17 10:00:00"):
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete", pa)), 1)
        with freeze_time("2026-10-17 11:05:00"):
            self._rodar()
        self.assertEqual(len(self._textos("assinar_lembrete", pa)), 2)

    def test_documentos_faltam_um_por_intervalo(self):
        self.outra.gz_adesao_docs_lembrete_horas = 0          # 0 desliga, só na B
        t0 = datetime(2026, 10, 13, 13, 0)
        cadastro = {"tipo": "cadastro", "t_nome": "Paula Pereira Prado"}
        with freeze_time(t0):
            faltando = self._pedido("pendente", termo=False, enviado=t0, documentos_pendentes=True,
                                    **cadastro)
            completo = self._pedido("pendente", termo=False, enviado=t0, foto_conta=PNG,
                                    foto_documento=PNG, foto_selfie=PNG, **cadastro)
            inclusao = self._pedido("pendente", termo=False, enviado=t0)
            na_b = self._pedido("pendente", company=self.outra, termo=False, enviado=t0,
                                documentos_pendentes=True, **cadastro)
            misto = self._pedido("aguardando_assinatura", enviado=t0, documentos_pendentes=True,
                                 **cadastro)
            self._rodar()
        with freeze_time(t0 + timedelta(hours=23)):
            self._rodar()
        self.assertFalse(self._textos("documentos_faltam"))
        with freeze_time(t0 + timedelta(hours=24, minutes=5)):
            self._rodar()
            self._rodar()
        textos = self._textos("documentos_faltam", faltando)
        self.assertEqual(len(textos), 1)
        # FM2 (2110a): a selfie só com a chave "Pedir selfie" da unidade (padrão desligada).
        self.assertIn("ainda precisamos de: a foto da conta de luz e a foto do documento (CNH, RG ou "
                      "CIN)", textos[0]["texto"])
        self.assertIn("/adesao/documentos/%s/" % faltando.id, textos[0]["texto"])
        self.assertIn(RODAPE_PROCESSO, textos[0]["texto"])
        self.assertEqual(textos[0]["finalidade"], FINALIDADE_PROCESSO)
        self.assertEqual(self._do_momento(faltando, "documentos_faltam").chave, "documentos_faltam:1")
        self.assertEqual(faltando.docs_lembretes, 1)
        for rec in (completo, inclusao, na_b):
            self.assertFalse(self._do_momento(rec, "documentos_faltam"))
        # Anti-spam: no mesmo pedido, uma mensagem por tempo de cada vez (a assinatura primeiro);
        # a outra só 2 h depois.
        self.assertEqual(len(self._textos("assinar_lembrete", misto)), 1)
        self.assertFalse(self._textos("documentos_faltam", misto))
        with freeze_time(t0 + timedelta(hours=25)):
            self._rodar()
        self.assertFalse(self._textos("documentos_faltam", misto))
        with freeze_time(t0 + timedelta(hours=26, minutes=10)):
            self._rodar()
        self.assertEqual(len(self._textos("documentos_faltam", misto)), 1)
        # Intervalo e máximo (2 por padrão).
        with freeze_time(t0 + timedelta(hours=47)):
            self._rodar()
        self.assertEqual(len(self._textos("documentos_faltam", faltando)), 1)
        with freeze_time(t0 + timedelta(hours=48, minutes=10)):
            self._rodar()
        self.assertEqual(len(self._textos("documentos_faltam", faltando)), 2)
        with freeze_time(t0 + timedelta(hours=100)):
            self._rodar()
        self.assertEqual(len(self._textos("documentos_faltam", faltando)), 2, "máximo de 2")
        self.assertEqual(faltando.docs_lembretes, 2)

    def test_conferencia_atrasada_desligada_por_padrao_e_uma_vez(self):
        agora = datetime(2026, 10, 15, 14, 0)                 # 11h em Brasília, 9h no Acre
        with freeze_time(agora):
            atrasado = self._pedido("pendente", termo=False, enviado=agora - timedelta(days=3),
                                    atrasada=True, prazo_em=agora - timedelta(hours=25))
            recente = self._pedido("pendente", termo=False, enviado=agora - timedelta(days=2),
                                   atrasada=True, prazo_em=agora - timedelta(hours=23))
            nao_marcado = self._pedido("pendente", termo=False, enviado=agora - timedelta(days=3),
                                       prazo_em=agora - timedelta(hours=30))
            ligado = self._pedido("pendente", company=self.outra, termo=False,
                                  enviado=agora - timedelta(days=3), atrasada=True,
                                  prazo_em=agora - timedelta(hours=25))
            mensagem = self.outra._gz_adesao_mensagens_garantir().filtered(
                lambda m: m.momento == "conferencia_atrasada")
            self.assertFalse(mensagem.ativo, "desligado por padrão")
            mensagem.ativo = True
            self._rodar()
            self._rodar()
        envio = self._do_momento(atrasado, "conferencia_atrasada")
        self.assertEqual(len(envio), 1)
        self.assertEqual(envio.estado, "desligado", "registrado, nada sai")
        self.assertFalse(self._textos("conferencia_atrasada", atrasado))
        self.assertFalse(self._do_momento(recente, "conferencia_atrasada"), "só 24 h depois do prazo")
        self.assertFalse(self._do_momento(nao_marcado, "conferencia_atrasada"))
        textos = self._textos("conferencia_atrasada", ligado)
        self.assertEqual(len(textos), 1)
        self.assertIn("continua na conferência da equipe da Convsul Unidade B", textos[0]["texto"])
        self.assertIn(RODAPE_PROCESSO, textos[0]["texto"])
        # Uma vez: nem dias depois, nem quando a unidade liga o momento depois.
        mensagem_a = self.unidade._gz_adesao_mensagens_garantir().filtered(
            lambda m: m.momento == "conferencia_atrasada")
        mensagem_a.ativo = True
        with freeze_time(agora + timedelta(days=2)):
            self._rodar()
        self.assertEqual(len(self._do_momento(atrasado, "conferencia_atrasada")), 1)
        self.assertFalse(self._textos("conferencia_atrasada", atrasado))
        self.assertEqual(len(self._textos("conferencia_atrasada", ligado)), 1)
        self.assertEqual(len(self._do_momento(recente, "conferencia_atrasada")), 1)
        self.assertEqual(len(self._textos("conferencia_atrasada", recente)), 1)

    def test_resumo_diario_hora_local_um_por_dia(self):
        sem_celular = self._responsavel("ad2r_resp_a2", self.unidade, False)
        enviado = datetime(2026, 10, 13, 13, 0)
        pa = self._pedido("pendente", termo=False, enviado=enviado)
        pb = self._pedido("pendente", company=self.outra, termo=False, enviado=enviado)
        with freeze_time("2026-10-15 10:50:00"):              # quinta, 7h50 em Brasília
            self.Adesao._cron_resumo_diario()
        self.assertFalse(self._resumos(self.unidade))
        with freeze_time("2026-10-15 11:10:00"):              # 8h10 em Brasília, 6h10 no Acre
            self.Adesao._cron_resumo_diario()
            email = self._resumos(self.unidade)
            self.assertEqual(len(email), 1)
            self.assertEqual(email.recipient_ids, (self.resp_a | sem_celular).partner_id)
            self.assertIn("Convsul Unidade A", email.subject)
            self.assertIn(pa.name, email.body_html)
            self.assertNotIn(pb.name, email.body_html, "só os pedidos da unidade")
            self.assertNotIn("52998224725", email.body_html)
            self.assertIn("Aviso automático do Odoo · %s" % self.unidade.name, email.body_html,
                          "o rodapé do layout é o da unidade")
            self.assertFalse(self._resumos(self.outra), "6h10 no Acre: ainda não")
            self.assertEqual(self.unidade.gz_adesao_resumo_em, date(2026, 10, 15))
            whats = self.Envio.search([("momento", "=", "resp_resumo"),
                                       ("company_id", "=", self.unidade.id)])
            self.assertEqual(whats.user_id, self.resp_a, "WhatsApp só a quem tem celular")
            self.assertEqual(whats.chave, "resumo:2026-10-15")
            self.assertFalse(whats.adesao_id)
            self.Adesao._cron_envios()
        texto = [e["texto"] for e in self._textos("resp_resumo") if e["fone"] == "+55 48 98888-1111"]
        self.assertEqual(len(texto), 1)
        self.assertIn("Resumo do autoatendimento — Convsul Unidade A, 15/10", texto[0])
        self.assertIn("Para aprovar: 1", texto[0])
        self.assertIn("/odoo/clinica-autoatendimento", texto[0])
        self.assertNotIn("52998224725", texto[0])
        with freeze_time("2026-10-15 12:30:00"):
            self.Adesao._cron_resumo_diario()
        self.assertEqual(len(self._resumos(self.unidade)), 1, "uma vez por dia")
        with freeze_time("2026-10-15 13:10:00"):              # 8h10 no Acre
            self.Adesao._cron_resumo_diario()
        email_b = self._resumos(self.outra)
        self.assertEqual(len(email_b), 1)
        self.assertEqual(email_b.recipient_ids, self.resp_b.partner_id)
        self.assertIn(pb.name, email_b.body_html)
        self.assertNotIn(pa.name, email_b.body_html)
        with freeze_time("2026-10-17 11:10:00"):              # sábado
            self.Adesao._cron_resumo_diario()
        self.assertEqual(len(self._resumos(self.unidade)), 1, "só em dia útil")
        with freeze_time("2026-10-19 11:10:00"):              # segunda
            self.Adesao._cron_resumo_diario()
        self.assertEqual(len(self._resumos(self.unidade)), 2)
        # A hora é da unidade; desligado, nada.
        self.unidade.gz_adesao_resumo_hora = 9.5
        self.outra.gz_adesao_resumo_ativo = False
        with freeze_time("2026-10-20 12:10:00"):              # 9h10 em Brasília
            self.Adesao._cron_resumo_diario()
        self.assertEqual(len(self._resumos(self.unidade)), 2)
        with freeze_time("2026-10-20 12:40:00"):              # 9h40
            self.Adesao._cron_resumo_diario()
        self.assertEqual(len(self._resumos(self.unidade)), 3)
        with freeze_time("2026-10-20 14:00:00"):
            self.Adesao._cron_resumo_diario()
        self.assertEqual(len(self._resumos(self.outra)), 1)

    def test_resumo_nao_sai_em_feriado_nacional(self):
        """Q9 (11/11/2026): "dia útil" é o do gz_base, com feriados — no feriado ninguém lê; o
        resumo sai no dia útil seguinte, com o que estiver pendente."""
        enviado = datetime(2026, 11, 17, 13, 0)
        pedido = self._pedido("pendente", termo=False, enviado=enviado)
        self.unidade.gz_adesao_resumo_em = date(2026, 11, 19)
        with freeze_time("2026-11-20 11:10:00"):              # sexta 20/11, Consciência Negra
            self.Adesao._cron_resumo_diario()
        self.assertFalse(self._resumos(self.unidade), "feriado nacional: não sai")
        self.assertEqual(self.unidade.gz_adesao_resumo_em, date(2026, 11, 19))
        with freeze_time("2026-11-23 11:10:00"):              # segunda
            self.Adesao._cron_resumo_diario()
        resumos = self._resumos(self.unidade)
        self.assertEqual(len(resumos), 1)
        self.assertIn(pedido.name, resumos.body_html)

    def test_resumo_lista_vazia_nao_envia(self):
        with freeze_time("2026-10-14 13:00:00"):
            ontem = datetime(2026, 10, 14, 13, 0)
            self._pedido("concluida", termo=False, enviado=ontem)
            self._pedido("cancelada", termo=False, enviado=ontem)
            self._pedido("identificada", termo=False)
            # termo enviado há 1 dia (menos que os 3 de "parado") e opt-out de 3 dias atrás
            self._pedido("aguardando_assinatura", enviado=ontem,
                         optout_em=ontem - timedelta(days=2))
        agora = datetime(2026, 10, 15, 11, 10)                # quinta, 8h10 em Brasília
        with freeze_time(agora):
            self.assertEqual(self.Adesao._gz_resumo_diario_dados(self.unidade, agora)["total"], 0)
            self.Adesao._cron_resumo_diario()
            self.Adesao._cron_envios()
        self.assertFalse(self._resumos(self.unidade))
        self.assertFalse(self.Envio.search([("momento", "=", "resp_resumo"),
                                            ("company_id", "=", self.unidade.id)]))
        self.assertFalse(self._textos("resp_resumo"))
        # O dia foi conferido: o resumo é "às 8h", não sai à tarde porque algo chegou depois.
        self.assertEqual(self.unidade.gz_adesao_resumo_em, date(2026, 10, 15))
        with freeze_time("2026-10-15 18:00:00"):
            self._pedido("pendente", termo=False, enviado=datetime(2026, 10, 15, 17, 0))
            self.Adesao._cron_resumo_diario()
        self.assertFalse(self._resumos(self.unidade))

    def test_resumo_repete_atrasados_todo_dia(self):
        with freeze_time("2026-10-14 13:00:00"):              # quarta
            atrasado = self._pedido("pendente", termo=False, enviado=datetime(2026, 10, 13, 13, 0),
                                    atrasada=True, prazo_em=datetime(2026, 10, 13, 15, 0),
                                    escalada_em=datetime(2026, 10, 13, 15, 10))
            parado = self._pedido("aguardando_assinatura", enviado=datetime(2026, 10, 10, 13, 0))
            recusado = self._pedido("pendente", termo=False, enviado=datetime(2026, 10, 13, 13, 0),
                                    termo_alerta="recusado")
            falhou = self._pedido("concluida", termo=False, enviado=datetime(2026, 10, 12, 13, 0),
                                  aviso_falhou=True)
            saiu = self._pedido("aguardando_assinatura", enviado=datetime(2026, 10, 14, 12, 0),
                                optout_em=datetime(2026, 10, 14, 12, 30))
            novo = self._pedido("pendente", termo=False, enviado=datetime(2026, 10, 14, 12, 0))
            de_outra = self._pedido("pendente", company=self.outra, termo=False, atrasada=True,
                                    enviado=datetime(2026, 10, 13, 13, 0),
                                    prazo_em=datetime(2026, 10, 13, 15, 0))
        dia1 = datetime(2026, 10, 15, 11, 10)                 # quinta, 8h10
        with freeze_time(dia1):
            self.assertEqual(self._secoes(self.unidade, dia1), {
                "atrasados": [atrasado.name], "aprovar": [novo.name], "termo": [recusado.name],
                "parado": [parado.name], "falhou": [falhou.name], "optout": [saiu.name]})
            self.Adesao._cron_resumo_diario()
            self.Adesao._cron_envios()
        email1 = self._resumos(self.unidade)
        self.assertEqual(len(email1), 1)
        for rec in (atrasado, parado, recusado, falhou, saiu, novo):
            self.assertIn(rec.name, email1.body_html)
        self.assertNotIn(de_outra.name, email1.body_html)
        for titulo in ("Atrasados", "Para aprovar", "Termo recusado ou vencido",
                       "Termo sem assinatura", "Aviso não entregue", "Pediu para sair do WhatsApp"):
            self.assertIn(titulo, email1.body_html)
        whats1 = [e["texto"] for e in self._textos("resp_resumo") if e["fone"] == "+55 48 98888-1111"]
        self.assertEqual(len(whats1), 1)
        self.assertIn("Atrasados: 1", whats1[0])

        # No dia seguinte o atrasado aparece de novo (a escalada antiga subia o tom uma vez só);
        # o opt-out já avisado ontem, não.
        dia2 = datetime(2026, 10, 16, 11, 10)                 # sexta, 8h10
        with freeze_time(dia2):
            self.assertEqual(self._secoes(self.unidade, dia2), {
                "atrasados": [atrasado.name], "aprovar": [novo.name], "termo": [recusado.name],
                "parado": [parado.name], "falhou": [falhou.name]})
            self.Adesao._cron_resumo_diario()
            self.Adesao._cron_envios()
        emails = self._resumos(self.unidade)
        self.assertEqual(len(emails), 2)
        self.assertIn(atrasado.name, emails[1].body_html)
        self.assertNotIn(saiu.name, emails[1].body_html)
        whats = self.Envio.search([("momento", "=", "resp_resumo"), ("user_id", "=", self.resp_a.id)])
        self.assertEqual(sorted(whats.mapped("chave")), ["resumo:2026-10-15", "resumo:2026-10-16"])
        self.assertEqual(len([e for e in self._textos("resp_resumo")
                              if e["fone"] == "+55 48 98888-1111"]), 2)
        self.assertEqual(atrasado.escalada_em, datetime(2026, 10, 13, 15, 10))

    def test_optout_em_processo_avisa_recepcao(self):
        Consent = self.env["wl.consent"].sudo()
        agora = datetime(2026, 10, 14, 13, 0)
        with freeze_time(agora):
            # Obra 0811 (BUG-12): no pedido de titular ativo as mensagens vão ao celular do
            # CADASTRO — o celular do próprio pedido só recebe na troca de celular a confirmar
            # (C1-1). `pa` e `pe` são esses pedidos (o número de quem fez o pedido).
            pa = self._pedido("aguardando_assinatura", enviado=agora, celular="48999881004",
                              troca_celular=True)
            rui = self.env["res.partner"].create({"name": "Rui Prado Lima",
                                                  "phone": "+55 (48) 99988-1004"})
            pb = self._pedido("pendente", company=self.outra, termo=False, enviado=agora,
                              celular=False, titular_id=rui.id)
            pc = self._pedido("concluida", termo=False, enviado=agora, celular="48999881004")
            pd = self._pedido("aguardando_assinatura", enviado=agora, celular="48999887766")
            pe = self._pedido("pendente", termo=False, enviado=agora, celular="48999881005",
                              troca_celular=True)
            Consent.set_state("(48) 99988-1004", "opted_out", source="Palavra-chave no WhatsApp")
            # O WhatsApp às vezes entrega o número sem o nono dígito.
            Consent.set_state("554899881005", "opted_out", source="Palavra-chave no WhatsApp")
        for rec in (pa, pb, pe):
            self.assertEqual(rec.optout_em, agora)
        self.assertFalse(pc.optout_em or pd.optout_em)
        nota = pa.message_ids.filtered(lambda m: "pediu para sair" in (m.body or ""))
        self.assertEqual(len(nota), 1)
        self.assertIn(self.resp_a.partner_id, nota.partner_ids, "notificação aos responsáveis")
        self.assertIn("final 1004", nota.body)
        self.assertNotIn("99988-1004", nota.body)
        self.assertEqual(len(self._atividades(pa, self.resp_a)), 1)
        self.assertEqual(len(self._atividades(pb, self.resp_b)), 1, "os responsáveis DA unidade")
        self.assertFalse(self._atividades(pb, self.resp_a))
        self.assertFalse(self._atividades(pc) or self._atividades(pd))
        # Repetir o SAIR não avisa de novo.
        with freeze_time(agora + timedelta(hours=1)):
            Consent.set_state("5548999881004", "opted_out", source="Palavra-chave no WhatsApp")
        self.assertEqual(len(self._atividades(pa)), 1)
        self.assertEqual(pa.optout_em, agora)
        # As mensagens do pedido continuam (finalidade "processo")...
        with freeze_time(agora + timedelta(hours=24, minutes=5)):
            self._rodar()
        textos = self._textos("assinar_lembrete", pa)
        self.assertEqual(len(textos), 1)
        self.assertEqual(textos[0]["finalidade"], FINALIDADE_PROCESSO)
        # ... e o opt-out entra no resumo do dia seguinte.
        manha = datetime(2026, 10, 15, 11, 10)
        self.assertEqual(sorted(self._secoes(self.unidade, manha)["optout"]),
                         sorted([pa.name, pe.name]))
        self.assertEqual(self._secoes(self.outra, manha)["optout"], [pb.name])

    # ── guarda (não vermelho) ───────────────────────────────────────────
    def test_optout_sem_processo_nao_avisa(self):
        Consent = self.env["wl.consent"].sudo()
        pedidos = (self._pedido("concluida", termo=False, celular="48999881004")
                   | self._pedido("cancelada", termo=False, celular="48999881004")
                   | self._pedido("identificada", termo=False, celular="48999881004")
                   | self._pedido("aguardando_assinatura", celular="48999887766"))
        Consent.set_state("(48) 99988-1004", "opted_out", source="Palavra-chave no WhatsApp")
        Consent.set_state("(48) 99988-7766", "opted_in", source="Cadastro")
        self.assertTrue(Consent.is_blocked("(48) 99988-1004"))
        for rec in pedidos:
            self.assertFalse(rec.optout_em)
            self.assertFalse(self._atividades(rec))
            self.assertFalse(rec.message_ids.filtered(lambda m: "pediu para sair" in (m.body or "")))
