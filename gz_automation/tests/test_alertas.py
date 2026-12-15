# -*- coding: utf-8 -*-
"""Testes dos alertas financeiros internos.

O que mais importa aqui não é enviar — é **não** enviar.

Um sistema de alertas que repete o mesmo aviso a cada ciclo do cron é
pior que nenhum: a equipe silencia o canal em dois dias, e a partir daí o
alerta crítico também deixa de ser lido. A maior parte dos casos abaixo
verifica silêncio, janela de horário e filtro de severidade.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_alertas_financeiros --stop-after-init
"""
from datetime import datetime, timedelta

from odoo import fields
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestAlertas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.company = cls.env.company
        # `context_today` e nao `date.today()`.
        #
        # A fonte usa `fields.Date.context_today`, que respeita o fuso
        # do usuario. `date.today()` e UTC.
        #
        # Em Brasilia (UTC-3), das 21h as 24h os dois DIVERGEM: a fatura
        # nasce vencendo "hoje" pelo relogio do teste e "ontem" pelo da
        # fonte — e cai em `contas_pagar_vencidas`.
        #
        # O teste passava de dia e falhava a noite. Rodamos a suite as
        # 22h56 e ele apareceu.
        cls.hoje = fields.Date.context_today(cls.env["res.company"])
        cls.Alerta = cls.env['gz.alerta']
        cls.Evento = cls.env['gz.alerta.evento']
        cls.Destinatario = cls.env['gz.alerta.destinatario']

        cls.evento_atencao = cls.Evento.create({
            'codigo': 'teste_atencao',
            'nome': 'Evento de atenção (teste)',
            'severidade': 'atencao',
            'janela_silencio_horas': 24,
        })
        cls.evento_critico = cls.Evento.create({
            'codigo': 'teste_critico',
            'nome': 'Evento crítico (teste)',
            'severidade': 'critico',
            'janela_silencio_horas': 0,
        })
        cls.evento_info = cls.Evento.create({
            'codigo': 'teste_info',
            'nome': 'Evento informativo (teste)',
            'severidade': 'informativo',
            'janela_silencio_horas': 24,
        })

        cls.usuario = cls.env['res.users'].create({
            'name': 'Analista Alertas',
            'login': 'gz_alertas_teste',
            'group_ids': [(4, cls.env.ref('base.group_user').id)],
        })

    def _destinatario(self, severidade='atencao', eventos=None, **kw):
        vals = {
            'name': 'Financeiro Teste',
            'company_id': self.company.id,
            'severidade_minima': severidade,
            'user_id': self.usuario.id,
            'hora_inicio': 0.0,
            'hora_fim': 24.0,
            'dias_uteis': False,
        }
        vals.update(kw)
        destinatario = self.Destinatario.create(vals)
        if eventos:
            destinatario.eventos_ids = [(6, 0, [e.id for e in eventos])]
        return destinatario

    # ══════════════════════════════════════════════════════════════════
    # 1. Deduplicação — o que impede a equipe de silenciar o canal
    # ══════════════════════════════════════════════════════════════════

    def test_emite_o_primeiro_alerta(self):
        self._destinatario()
        alerta = self.Alerta.gz_emitir(
            'teste_atencao', 'Título', 'Mensagem')
        self.assertTrue(alerta)

    def test_nao_repete_dentro_da_janela_de_silencio(self):
        """Cron horário repetindo o mesmo aviso é o modo de falha central."""
        self._destinatario()
        self.Alerta.gz_emitir('teste_atencao', 'Título', 'Mensagem')
        segundo = self.Alerta.gz_emitir('teste_atencao', 'Título', 'Mensagem')
        self.assertFalse(segundo)

    def test_repete_quando_a_situacao_muda(self):
        """"3 títulos vencendo" e "5 títulos vencendo" são avisos diferentes."""
        self._destinatario()
        self.Alerta.gz_emitir(
            'teste_atencao', '3 títulos vencendo', 'msg',
            assinatura='vencendo|3')
        segundo = self.Alerta.gz_emitir(
            'teste_atencao', '5 títulos vencendo', 'msg',
            assinatura='vencendo|5')
        self.assertTrue(segundo)

    def test_janela_zero_sempre_emite(self):
        """Reservado a eventos pontuais: rejeição de nota, alçada."""
        self._destinatario(severidade='critico')
        self.Alerta.gz_emitir('teste_critico', 'Rejeição', 'msg')
        segundo = self.Alerta.gz_emitir('teste_critico', 'Rejeição', 'msg')
        self.assertTrue(segundo)

    def test_silencio_e_por_empresa(self):
        outra = self.env['res.company'].create({'name': 'Empresa Alerta 2'})
        self._destinatario()
        self._destinatario(name='Financeiro Filial', company_id=outra.id)
        self.Alerta.gz_emitir('teste_atencao', 'Título', 'msg')
        segundo = self.Alerta.gz_emitir(
            'teste_atencao', 'Título', 'msg', company=outra)
        self.assertTrue(
            segundo, 'Empresas diferentes não compartilham silêncio.')

    def test_evento_inexistente_nao_quebra(self):
        """Módulo que emite um código não cadastrado não pode derrubar o cron."""
        self.assertFalse(
            self.Alerta.gz_emitir('codigo_que_nao_existe', 'x', 'y'))

    def test_evento_desativado_nao_emite(self):
        self._destinatario()
        self.evento_atencao.active = False
        self.assertFalse(
            self.Alerta.gz_emitir('teste_atencao', 'Título', 'msg'))

    # ══════════════════════════════════════════════════════════════════
    # 2. Severidade e filtro de destinatário
    # ══════════════════════════════════════════════════════════════════

    def test_destinatario_critico_nao_recebe_atencao(self):
        dest = self._destinatario(severidade='critico')
        self.assertFalse(dest._gz_aceita('teste_atencao', 'atencao'))

    def test_destinatario_critico_recebe_critico(self):
        dest = self._destinatario(severidade='critico')
        self.assertTrue(dest._gz_aceita('teste_critico', 'critico'))

    def test_destinatario_informativo_recebe_tudo(self):
        dest = self._destinatario(severidade='informativo')
        for sev in ('critico', 'atencao', 'informativo'):
            self.assertTrue(dest._gz_aceita('qualquer', sev), sev)

    def test_filtro_por_evento_restringe(self):
        dest = self._destinatario(
            severidade='informativo', eventos=[self.evento_critico])
        self.assertTrue(dest._gz_aceita('teste_critico', 'critico'))
        self.assertFalse(dest._gz_aceita('teste_atencao', 'atencao'))

    def test_sem_filtro_recebe_todos_os_eventos(self):
        dest = self._destinatario(severidade='informativo')
        self.assertTrue(dest._gz_aceita('qualquer_codigo', 'atencao'))

    # ══════════════════════════════════════════════════════════════════
    # 3. Janela de horário
    # ══════════════════════════════════════════════════════════════════

    def test_atencao_respeita_a_janela_de_horario(self):
        dest = self._destinatario(hora_inicio=8.0, hora_fim=18.0,
                                  dias_uteis=False)
        madrugada = datetime(2026, 3, 4, 3, 0)   # quarta, 3h
        self.assertFalse(dest._gz_aceita('x', 'atencao', agora=madrugada))

    def test_atencao_passa_dentro_da_janela(self):
        dest = self._destinatario(hora_inicio=8.0, hora_fim=18.0,
                                  dias_uteis=False)
        comercial = datetime(2026, 3, 4, 10, 30)
        self.assertTrue(dest._gz_aceita('x', 'atencao', agora=comercial))

    def test_critico_ignora_horario(self):
        """Prazo legal não espera o expediente."""
        dest = self._destinatario(severidade='critico',
                                  hora_inicio=8.0, hora_fim=18.0)
        madrugada = datetime(2026, 3, 4, 3, 0)
        self.assertTrue(dest._gz_aceita('x', 'critico', agora=madrugada))

    def test_dias_uteis_bloqueia_fim_de_semana(self):
        dest = self._destinatario(dias_uteis=True,
                                  hora_inicio=0.0, hora_fim=24.0)
        sabado = datetime(2026, 3, 7, 10, 0)
        self.assertEqual(sabado.weekday(), 5)
        self.assertFalse(dest._gz_aceita('x', 'atencao', agora=sabado))

    def test_critico_ignora_fim_de_semana(self):
        dest = self._destinatario(severidade='critico', dias_uteis=True)
        domingo = datetime(2026, 3, 8, 10, 0)
        self.assertTrue(dest._gz_aceita('x', 'critico', agora=domingo))

    # ══════════════════════════════════════════════════════════════════
    # 4. Despacho e registro
    # ══════════════════════════════════════════════════════════════════

    def test_alerta_cria_atividade_para_o_usuario(self):
        self._destinatario()
        alerta = self.Alerta.gz_emitir('teste_atencao', 'Título', 'Mensagem')
        self.assertIn('atividade', alerta.canais_enviados)
        self.assertTrue(self.env['mail.activity'].search_count([
            ('user_id', '=', self.usuario.id)]))

    def test_sem_destinatario_registra_o_alerta_mesmo_assim(self):
        """"Isso foi avisado?" é a primeira pergunta quando um prazo é perdido."""
        alerta = self.Alerta.gz_emitir('teste_atencao', 'Título', 'Mensagem')
        self.assertTrue(alerta)
        self.assertTrue(alerta.falhas)
        self.assertIn('destinatário', alerta.falhas.lower())

    def test_falha_de_canal_nao_derruba_o_alerta(self):
        dest = self._destinatario()
        dest.user_id = False   # sem usuário, sem atividade
        alerta = self.Alerta.gz_emitir('teste_atencao', 'Título', 'msg')
        self.assertTrue(alerta, 'O registro tem de existir de qualquer forma.')

    def test_alerta_guarda_o_vinculo_com_o_registro(self):
        self._destinatario()
        parceiro = self.env['res.partner'].create({'name': 'Alvo Alerta'})
        alerta = self.Alerta.gz_emitir(
            'teste_atencao', 'Título', 'msg',
            res_model='res.partner', res_id=parceiro.id)
        self.assertEqual(alerta.res_model, 'res.partner')
        self.assertEqual(alerta.res_id, parceiro.id)

    def test_destinatario_de_outra_empresa_nao_recebe(self):
        outra = self.env['res.company'].create({'name': 'Empresa Alerta 3'})
        self._destinatario(name='Da Filial', company_id=outra.id)
        alerta = self.Alerta.gz_emitir('teste_atencao', 'Título', 'msg')
        self.assertNotIn('Da Filial', alerta.destinatarios or '')

    # ══════════════════════════════════════════════════════════════════
    # 5. Fontes e cron
    # ══════════════════════════════════════════════════════════════════


    def _gz_numero_latam(self, move):
        """Preenche o número exigido pela localização latino-americana.

        Com ``l10n_latam_invoice_document`` instalado, fatura de fornecedor
        não posta sem ``l10n_latam_document_number`` — a validação recusa
        com "Defina o número do documento".

        Em produção isso vem do XML da NF-e, via ``_gz_numero_documento``.
        No teste não há XML, então o número é sintético. Sem isto, 17
        testes falhavam no ``action_post`` antes de chegar no que
        verificam.
        """
        if 'l10n_latam_document_number' not in move._fields:
            return
        if move.move_type not in ('in_invoice', 'in_refund'):
            return
        if move.l10n_latam_document_number:
            return
        if not move.l10n_latam_document_type_id:
            tipo = self.env['l10n_latam.document.type'].search(
                [('country_id.code', '=', 'BR')], limit=1)
            if tipo:
                move.l10n_latam_document_type_id = tipo
        move.l10n_latam_document_number = str(
            abs(hash(str(move.id))) % 900000 + 100000)
    def _fatura(self, tipo='in_invoice', vencimento=None, postar=True,
                valor=1000.0):
        parceiro = self.env['res.partner'].create({'name': 'Parte Alerta'})
        vencimento = vencimento or self.hoje
        move = self.env['account.move'].create({
            'move_type': tipo,
            'partner_id': parceiro.id,
            'invoice_date': vencimento,
            'date': vencimento,
            'invoice_date_due': vencimento,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Item', 'quantity': 1, 'price_unit': valor,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        # invoice_date_due é compute com store=True: o Odoo o recalcula
        # a partir do prazo de pagamento do parceiro ao postar, e o
        # valor passado no create se perde.
        #
        # O teste de vencidas passava por acaso — a data recalculada
        # continuava no passado. O de "vence hoje" falhava porque a
        # recomputação a empurrava para frente.
        #
        # Sem prazo de pagamento, o vencimento fica igual à data da
        # fatura, que é o que a fixture quer.
        if "property_supplier_payment_term_id" in parceiro._fields:
            parceiro.property_supplier_payment_term_id = False
        if "property_payment_term_id" in parceiro._fields:
            parceiro.property_payment_term_id = False
        if postar:
            self._gz_numero_latam(move)
            move.action_post()
            # Reafirma o vencimento depois de postar: o compute roda
            # nesse momento e sobrescreve o valor do create. readonly=False
            # permite a escrita manual, que é o que a recepção faz na tela.
            if vencimento and move.invoice_date_due != vencimento:
                move.invoice_date_due = vencimento
        return move

    def test_fonte_detecta_contas_a_pagar_de_hoje(self):
        self._fatura(vencimento=self.hoje)
        codigos = [f['codigo']
                   for f in self.Alerta._gz_fontes(self.company)]
        self.assertIn('contas_pagar_hoje', codigos)

    def test_fonte_detecta_contas_a_pagar_vencidas(self):
        self._fatura(vencimento=self.hoje - timedelta(days=10))
        codigos = [f['codigo']
                   for f in self.Alerta._gz_fontes(self.company)]
        self.assertIn('contas_pagar_vencidas', codigos)

    def test_fonte_ignora_rascunho(self):
        self._fatura(vencimento=self.hoje, postar=False)
        codigos = [f['codigo']
                   for f in self.Alerta._gz_fontes(self.company)]
        self.assertNotIn('contas_pagar_hoje', codigos)

    def test_toda_fonte_tem_o_formato_esperado(self):
        self._fatura(vencimento=self.hoje)
        for fonte in self.Alerta._gz_fontes(self.company):
            for chave in ('codigo', 'titulo', 'mensagem'):
                self.assertIn(chave, fonte)
            self.assertGreater(len(fonte['mensagem']), 20, fonte['codigo'])

    def test_cron_nao_quebra_com_base_vazia(self):
        self.Alerta._gz_cron_verificar()

    def test_cron_rodado_duas_vezes_nao_duplica(self):
        """É o teste que representa o uso real: cron de hora em hora."""
        self._destinatario()
        self._fatura(vencimento=self.hoje)
        self.Alerta._gz_cron_verificar()
        antes = self.Alerta.search_count([])
        self.Alerta._gz_cron_verificar()
        self.assertEqual(self.Alerta.search_count([]), antes)

    # ══════════════════════════════════════════════════════════════════
    # 6. Resumo diário
    # ══════════════════════════════════════════════════════════════════

    def test_resumo_e_emitido_mesmo_sem_pendencia(self):
        """"Tudo em ordem" também é informação que alguém precisa ter."""
        self._destinatario(severidade='informativo')
        self.Alerta._gz_cron_resumo_diario()
        self.assertTrue(self.Alerta.search_count([
            ('codigo', '=', 'resumo_diario')]))

    def test_resumo_traz_receber_e_pagar(self):
        corpo = self.Alerta._gz_montar_resumo(self.company)
        self.assertIn('receber', corpo.lower())
        self.assertIn('pagar', corpo.lower())

    def test_resumo_nao_se_repete_no_mesmo_dia(self):
        self._destinatario(severidade='informativo')
        self.Alerta._gz_cron_resumo_diario()
        antes = self.Alerta.search_count([('codigo', '=', 'resumo_diario')])
        self.Alerta._gz_cron_resumo_diario()
        self.assertEqual(
            self.Alerta.search_count([('codigo', '=', 'resumo_diario')]),
            antes)

    def test_destinatario_de_atencao_nao_recebe_o_resumo(self):
        """Resumo é informativo: só vai para quem pediu por ele."""
        dest = self._destinatario(severidade='atencao')
        self.assertFalse(dest._gz_aceita('resumo_diario', 'informativo'))

    def test_regras_multiempresa_existem(self):
        """Alerta carrega posição financeira no texto."""
        for xmlid in ('gz_automation.rule_gz_alerta_company',
                      'gz_automation.rule_gz_alerta_destinatario_company'):
            regra = self.env.ref(xmlid, raise_if_not_found=False)
            self.assertTrue(regra, xmlid)
            self.assertTrue(getattr(regra, 'global'), xmlid)
