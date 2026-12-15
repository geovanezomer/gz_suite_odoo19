# -*- coding: utf-8 -*-
"""Convênio automático, preço com vínculo e linha do serviço (tarefa T4).

O que estes testes protegem, na ordem dos vermelhos da decisão (§4.2):

1. a consulta criada só com paciente e profissional (como o portal, o app
   e o assistente criam) sai com o convênio e a carteirinha — antes eles
   só se preenchiam por onchange de tela;
2. o preço segue a CARTEIRINHA da consulta. Antes, `gz_preco_para`
   buscava "um" vínculo com `limit=1` sem ordem própria: quem tem dois
   convênios pagava pelo vínculo mais recente, qualquer que fosse a
   carteirinha apresentada;
3. a data do preço é a data LOCAL do atendimento. Às 22h30 de
   Florianópolis já é o dia seguinte em UTC, e o preço (e o teto do mês)
   saíam do dia seguinte;
4. finalizar a consulta lança o procedimento do serviço, uma vez só e
   com o preço congelado (D6);
5. a linha diz de quem é o benefício: com benefício, associado ainda no
   prazo para uso do desconto, ou particular — com o convênio congelado;
6. a linha lançada na finalização conta no teto de incluídos do mês;
7. nenhuma mensagem fala em "operadora" ou "glosar": a Convsul é
   convênio de DESCONTO, não plano de saúde.

Os demais testes guardam o que já valia e não pode mudar (particular
explícito, ninguém escolhido sozinho quando há dúvida).

Rodar: --test-tags gz_up_t4
"""
import re
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged

FUSO = "America/Sao_Paulo"
PROIBIDO = re.compile(r"operadora|glos[ae]", re.IGNORECASE)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t4")
class TestConvenioPreco(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        # Configuração fixada no teste (armadilha da skill): o fuso da
        # filial decide a data local, e a validação da grade do
        # profissional recusaria horários fora da disponibilidade.
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.gz_validar_agenda_profissional = False
        cls.empresa.gz_habilitar_financeiro = True
        cls.fuso = pytz.timezone(FUSO)

        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Linha = cls.env["gz.clinica.consulta.procedimento"]
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Copart = cls.env["gz.clinica.convenio.coparticipacao"]
        cls.Plano = cls.env["gz.clinica.plano.comercial"]

        Partner = cls.env["res.partner"]
        cls.conv_a = Partner.create({
            "name": "Cooperativa A (T4)", "is_company": True,
            "is_convenio": True})
        cls.conv_b = Partner.create({
            "name": "Empresa B (T4)", "is_company": True,
            "is_convenio": True})

        cls.proc_consulta = cls._procedimento("Consulta clínica (T4)", 150.0)
        cls.eletro = cls._procedimento("Eletrocardiograma (T4)", 100.0)
        cls.Copart.create([
            {"convenio_id": cls.conv_a.id,
             "procedimento_id": cls.proc_consulta.id,
             "tipo_valor": "valor_fixo", "valor_associado": 40.0},
            {"convenio_id": cls.conv_b.id,
             "procedimento_id": cls.proc_consulta.id,
             "tipo_valor": "valor_fixo", "valor_associado": 25.0},
            {"convenio_id": cls.conv_a.id, "procedimento_id": cls.eletro.id,
             "tipo_valor": "valor_fixo", "valor_associado": 35.0},
        ])

        Tipo = cls.env["gz.clinica.tipo.consulta"]
        cls.servico = Tipo.create({
            "name": "Consulta com procedimento (T4)", "tipo": "medica",
            "procedimento_id": cls.proc_consulta.id})
        cls.servico_sem_proc = Tipo.create({
            "name": "Consulta sem procedimento (T4)", "tipo": "medica"})

        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Preço (T4)", "is_profissional_saude": True,
            "company_id": cls.empresa.id})
        cls._seq = 0

    # ── auxiliares ───────────────────────────────────────────────────
    @classmethod
    def _procedimento(cls, nome, valor):
        produto = cls.env["product.product"].create({
            "name": nome, "type": "service", "list_price": valor})
        return cls.env["gz.clinica.procedimento"].create({
            "name": nome, "tipo": "medico", "valor": valor,
            "product_id": produto.id})

    def _paciente(self, nome):
        return self.env["res.partner"].create(
            {"name": "%s (T4)" % nome, "is_paciente": True, "data_nascimento": "1985-01-01"})

    def _vinculo(self, paciente, convenio, numero=None, **extra):
        vals = {"paciente_id": paciente.id, "convenio_id": convenio.id,
                "numero_identificacao": numero or "T4-%s-%s" % (
                    paciente.id, convenio.id)}
        vals.update(extra)
        return self.Vinculo.create(vals)

    def _utc(self, dia, hora, minuto=0):
        """Hora LOCAL da filial → datetime UTC ingênuo (como o banco)."""
        local = self.fuso.localize(datetime.combine(dia, time(hora, minuto)))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    def _hoje_local(self):
        return pytz.UTC.localize(fields.Datetime.now()).astimezone(
            self.fuso).date()

    def _consulta(self, paciente, quando=None, **extra):
        """Cada consulta num horário próprio: a regra de conflito do
        profissional recusaria duas no mesmo intervalo."""
        type(self)._seq += 1
        vals = {
            "paciente_id": paciente.id,
            "profissional_id": self.prof.id,
            "company_id": self.empresa.id,
            "data_hora": quando or fields.Datetime.now()
            + timedelta(days=2, hours=type(self)._seq),
        }
        vals.update(extra)
        return self.Consulta.create(vals)

    def _em_atendimento(self, paciente, servico=None, **extra):
        return self._consulta(
            paciente, estado="em_atendimento",
            tipo_consulta_id=(servico or self.servico).id, **extra)

    # ══════════════════════════════════════════════════════════════════
    # 1. Convênio e carteirinha automáticos
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_1_convenio_e_carteirinha_automaticos(self):
        """Portal, app e assistente criam a consulta só com paciente e
        profissional. O onchange de tela não roda ali, e o convênio
        ficava vazio: o atendimento saía particular para o associado."""
        paciente = self._paciente("Associada automática")
        vinculo = self._vinculo(paciente, self.conv_a)
        consulta = self.Consulta.create({
            "paciente_id": paciente.id,
            "profissional_id": self.prof.id,
        })
        self.assertEqual(consulta.convenio_id, self.conv_a,
                         "A consulta sem tela saiu sem convênio.")
        self.assertEqual(consulta.gz_carteirinha_id, vinculo)

        # A carteirinha informada define o convênio (era só onchange).
        dois = self._paciente("Dois convênios")
        self._vinculo(dois, self.conv_a)
        v_b = self._vinculo(dois, self.conv_b)
        pela_carteirinha = self._consulta(dois, gz_carteirinha_id=v_b.id)
        self.assertEqual(pela_carteirinha.convenio_id, self.conv_b)

        # Trocar o paciente recalcula pelo vínculo do NOVO paciente.
        particular = self._paciente("Particular")
        consulta.paciente_id = particular
        self.assertFalse(consulta.convenio_id)
        self.assertFalse(consulta.gz_carteirinha_id)
        consulta.paciente_id = paciente
        self.assertEqual(consulta.gz_carteirinha_id, vinculo)

    def test_particular_explicito_continua_particular(self):
        """`convenio_id: False` nos valores é escolha de quem agendou."""
        paciente = self._paciente("Escolheu particular")
        self._vinculo(paciente, self.conv_a)
        consulta = self._consulta(paciente, convenio_id=False)
        self.assertFalse(consulta.convenio_id)
        self.assertFalse(consulta.gz_carteirinha_id)

    def test_convenio_escolhido_a_mao_fica(self):
        """O convênio que a clínica atende sem cadastro prévio continua
        preenchível: não ganha a carteirinha de OUTRO convênio e não se
        perde quando a consulta é remarcada."""
        paciente = self._paciente("Convênio sem cadastro")
        self._vinculo(paciente, self.conv_a)
        consulta = self._consulta(paciente, convenio_id=self.conv_b.id)
        self.assertEqual(consulta.convenio_id, self.conv_b)
        self.assertFalse(consulta.gz_carteirinha_id)
        consulta.data_hora = consulta.data_hora + timedelta(days=1)
        self.assertEqual(consulta.convenio_id, self.conv_b)
        self.assertFalse(consulta.gz_carteirinha_id)

    def test_duvida_nao_escolhe_sozinho(self):
        """Dois vínculos válidos: escolher é de quem atende."""
        paciente = self._paciente("Dois válidos")
        self._vinculo(paciente, self.conv_a)
        self._vinculo(paciente, self.conv_b)
        consulta = self._consulta(paciente)
        self.assertFalse(consulta.convenio_id)
        self.assertFalse(consulta.gz_carteirinha_id)

    def test_carteirinha_vencida_na_data_nao_entra_sozinha(self):
        """Vale a data da consulta: a carteirinha que vence antes dela
        não é sugerida."""
        paciente = self._paciente("Vence antes")
        hoje = self._hoje_local()
        self._vinculo(paciente, self.conv_a,
                      data_validade=hoje + timedelta(days=5))
        consulta = self._consulta(
            paciente, quando=self._utc(hoje + timedelta(days=10), 10))
        self.assertFalse(consulta.convenio_id)
        self.assertFalse(consulta.gz_carteirinha_id)

    # ══════════════════════════════════════════════════════════════════
    # 2. O preço segue a carteirinha
    # ══════════════════════════════════════════════════════════════════
    def test_trocar_o_procedimento_reprecifica_a_linha(self):
        """Na tela os valores da linha são só leitura (o onchange não os
        envia): trocar o procedimento de uma linha já gravada mantinha o
        preço do procedimento anterior. O servidor reprecifica pela fonte
        única; quem grava o preço junto (plano, import) é respeitado."""
        paciente = self._paciente("Troca de procedimento")
        self._vinculo(paciente, self.conv_a)
        consulta = self._em_atendimento(paciente, servico=self.servico_sem_proc)
        linha = self.Linha.create({
            "consulta_id": consulta.id, "procedimento_id": self.proc_consulta.id})
        self.assertEqual(linha.valor_associado, 40.0)
        linha.write({"procedimento_id": self.eletro.id})
        self.assertEqual(
            (linha.valor_particular, linha.valor_associado), (100.0, 35.0),
            "A linha ficou com o preço do procedimento anterior")
        linha.write({"procedimento_id": self.proc_consulta.id,
                     "valor_associado": 12.0, "tipo_valor": "valor_fixo"})
        self.assertEqual(linha.valor_associado, 12.0,
                         "Preço gravado junto com o procedimento é mantido")

    def test_vermelho_2_dois_vinculos_preco_segue_a_carteirinha(self):
        """O vínculo A foi criado primeiro; a busca antiga (`limit=1`,
        ordem `ativo desc, id desc`) devolvia sempre o B, o mais
        recente — e o associado pagava pela tabela do convênio errado."""
        paciente = self._paciente("Paulo Dois Vínculos")
        v_a = self._vinculo(paciente, self.conv_a)
        v_b = self._vinculo(paciente, self.conv_b)

        com_a = self._consulta(paciente, gz_carteirinha_id=v_a.id)
        linha_a = self.Linha.create({
            "consulta_id": com_a.id,
            "procedimento_id": self.proc_consulta.id})
        self.assertEqual(linha_a.valor_associado, 40.0,
                         "O preço não seguiu a carteirinha da consulta.")
        self.assertEqual(linha_a.convenio_id, self.conv_a)

        com_b = self._consulta(paciente, gz_carteirinha_id=v_b.id)
        linha_b = self.Linha.create({
            "consulta_id": com_b.id,
            "procedimento_id": self.proc_consulta.id})
        self.assertEqual(linha_b.valor_associado, 25.0)
        self.assertEqual(linha_b.convenio_id, self.conv_b)

        # A fonte única devolve o vínculo usado.
        preco = self.Copart.gz_preco_para(
            paciente, self.proc_consulta, vinculo=v_a)
        self.assertEqual(preco["vinculo_id"], v_a.id)
        self.assertEqual(preco["valor_associado"], 40.0)

        # Sem carteirinha, a ordem é determinística: o convênio da filial
        # primeiro; depois a adesão mais recente; no empate, o último.
        self.conv_a.convenio_company_id = self.empresa
        preco = self.Copart.gz_preco_para(paciente, self.proc_consulta)
        self.assertEqual(preco["vinculo_id"], v_a.id)
        self.conv_a.convenio_company_id = False
        preco = self.Copart.gz_preco_para(paciente, self.proc_consulta)
        self.assertEqual(preco["vinculo_id"], v_b.id)
        self.assertEqual(preco["valor_associado"], 25.0)

    # ══════════════════════════════════════════════════════════════════
    # 3. Data local
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_3_22h30_do_ultimo_dia_usa_a_regra_do_dia(self):
        """22h30 em Florianópolis é 01h30 do dia seguinte em UTC.

        O preço usava `data_hora.date()` (UTC): a consulta da noite do
        último dia de vigência pegava a regra nova, e a do último dia do
        mês contava no teto do mês seguinte."""
        paciente = self._paciente("Consulta da noite")
        self._vinculo(paciente, self.conv_a)
        dia = self._hoje_local() + timedelta(days=10)
        antiga = self.Copart.search([
            ("convenio_id", "=", self.conv_a.id),
            ("procedimento_id", "=", self.eletro.id)])
        antiga.vigencia_fim = dia
        self.Copart.create({
            "convenio_id": self.conv_a.id, "procedimento_id": self.eletro.id,
            "tipo_valor": "valor_fixo", "valor_associado": 50.0,
            "vigencia_inicio": dia + timedelta(days=1)})

        noite = self._consulta(paciente, quando=self._utc(dia, 22, 30))
        self.assertEqual(noite._gz_data_local(), dia)
        linha = self.Linha.create({
            "consulta_id": noite.id, "procedimento_id": self.eletro.id})
        self.assertEqual(linha.valor_associado, 35.0,
                         "Usou a regra do dia seguinte (data em UTC).")
        self.assertEqual(linha.regra_id, antiga)

        # O mesmo vale para o teto do mês: a consulta das 22h30 do último
        # dia do mês é do mês LOCAL dela.
        conv_t = self.env["res.partner"].create({
            "name": "Cooperativa com teto (T4)", "is_company": True,
            "is_convenio": True})
        self.Copart.create({
            "convenio_id": conv_t.id,
            "procedimento_id": self.proc_consulta.id,
            "tipo_valor": "incluido"})
        self.Plano.create({
            "name": "Teto 1 (T4)", "convenio_id": conv_t.id,
            "vigencia_inicio": "2020-01-01", "teto_incluidos_mes": 1})
        associado = self._paciente("Teto no fim do mês")
        self._vinculo(associado, conv_t)
        fim_mes = (self._hoje_local() + relativedelta(months=1)).replace(
            day=1) + relativedelta(months=1) - timedelta(days=1)
        ultima = self._consulta(associado, quando=self._utc(fim_mes, 22, 30))
        incluida = self.Linha.create({
            "consulta_id": ultima.id,
            "procedimento_id": self.proc_consulta.id})
        self.assertEqual(incluida.tipo_valor, "incluido")
        preco = self.Copart.gz_preco_para(
            associado, self.proc_consulta, fim_mes)
        self.assertEqual(preco["tipo"], "particular",
                         "A consulta das 22h30 do último dia não contou "
                         "no teto do mês dela.")

    # ══════════════════════════════════════════════════════════════════
    # 4. Linha automática na finalização (D6)
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_4_finalizar_lanca_o_servico_uma_vez(self):
        """O procedimento do serviço (`tipo_consulta.procedimento_id`)
        não era lido em lugar nenhum: a consulta finalizada ficava fora
        da produção, do benefício e do teto."""
        paciente = self._paciente("Finalizada")
        self._vinculo(paciente, self.conv_a)
        consulta = self._em_atendimento(paciente)
        consulta.action_finalizar_atendimento()
        linha = consulta.procedimento_ids
        self.assertEqual(len(linha), 1,
                         "Finalizar não lançou o procedimento do serviço.")
        self.assertTrue(linha.gz_automatica)
        self.assertEqual(linha.procedimento_id, self.proc_consulta)
        self.assertEqual(
            (linha.valor_particular, linha.valor_associado,
             linha.valor_beneficio), (150.0, 40.0, 110.0))
        self.assertEqual(linha.convenio_id, self.conv_a)
        self.assertEqual(linha.categoria, "associado_beneficio")
        self.assertEqual(linha.data_hora, consulta.data_hora)
        self.assertEqual(linha.profissional_id, consulta.profissional_id)
        self.assertEqual((linha.total_particular, linha.total_beneficio),
                         (150.0, 110.0))

        # Congelado e idempotente: a tabela muda, chamar de novo não
        # duplica nem reprecifica.
        regra = linha.regra_id
        regra.vigencia_fim = consulta._gz_data_local() - timedelta(days=1)
        self.Copart.create({
            "convenio_id": self.conv_a.id,
            "procedimento_id": self.proc_consulta.id,
            "tipo_valor": "valor_fixo", "valor_associado": 60.0,
            "vigencia_inicio": consulta._gz_data_local()})
        self.assertFalse(consulta._gz_lancar_procedimento_do_servico())
        self.assertEqual(consulta.procedimento_ids, linha)
        self.assertEqual(linha.valor_associado, 40.0)

        # Lançado à mão antes de finalizar: não duplica.
        outra = self._em_atendimento(paciente)
        manual = self.Linha.create({
            "consulta_id": outra.id,
            "procedimento_id": self.proc_consulta.id})
        outra.action_finalizar_atendimento()
        self.assertEqual(outra.procedimento_ids, manual)
        self.assertFalse(manual.gz_automatica)

        # Criada já finalizada (registro retroativo): também lança.
        retro = self._consulta(paciente, estado="finalizada",
                               tipo_consulta_id=self.servico.id)
        self.assertEqual(retro.procedimento_ids.procedimento_id,
                         self.proc_consulta)

        # Particular: a linha tem valor e a consulta fica "falta faturar".
        particular = self._em_atendimento(self._paciente("Sem convênio"))
        particular.action_finalizar_atendimento()
        linha_p = particular.procedimento_ids
        self.assertEqual((linha_p.valor_associado, linha_p.categoria),
                         (150.0, "particular"))
        self.assertFalse(linha_p.convenio_id)
        self.assertTrue(particular.gz_fatura_pendente)

        # Serviço sem procedimento: nada a lançar.
        sem = self._em_atendimento(paciente, servico=self.servico_sem_proc)
        sem.action_finalizar_atendimento()
        self.assertFalse(sem.procedimento_ids)

        # A dentista não tem ACL na linha de procedimento: finalizar não
        # pode depender disso — a linha é lançada pelo sistema.
        usuario = self.env["res.users"].create({
            "name": "Dentista (T4)", "login": "dentista_t4@teste",
            "company_id": self.empresa.id,
            "company_ids": [(6, 0, [self.empresa.id])],
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_dentista").id])],
        })
        dentista = self.env["hr.employee"].create({
            "name": "Dentista (T4)", "is_profissional_saude": True,
            "company_id": self.empresa.id, "user_id": usuario.id})
        da_dentista = self._em_atendimento(
            self._paciente("Paciente da dentista"),
            profissional_id=dentista.id)
        da_dentista.with_user(usuario).action_finalizar_atendimento()
        self.assertEqual(da_dentista.estado, "finalizada")
        self.assertEqual(da_dentista.procedimento_ids.procedimento_id,
                         self.proc_consulta)

    # ══════════════════════════════════════════════════════════════════
    # 5. Categoria e convênio congelado na linha
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_5_prazo_de_uso_e_associado_sem_beneficio(self):
        """Hoje "particular" mistura três situações. O prazo para uso do
        desconto devolve preço particular, mas a pessoa é associada — o
        relatório precisa separar."""
        conv_p = self.env["res.partner"].create({
            "name": "Cooperativa com prazo (T4)", "is_company": True,
            "is_convenio": True})
        self.Copart.create({
            "convenio_id": conv_p.id, "procedimento_id": self.eletro.id,
            "tipo_valor": "valor_fixo", "valor_associado": 35.0})
        self.Plano.create({
            "name": "Prazo 30 dias (T4)", "convenio_id": conv_p.id,
            "vigencia_inicio": "2020-01-01",
            "prazo_ids": [(0, 0, {"descricao": "Todos", "dias": 30,
                                  "aplica_todos": True})]})
        recem = self._paciente("Recém-chegada")
        self._vinculo(recem, conv_p)
        no_prazo = self.Linha.create({
            "consulta_id": self._consulta(recem).id,
            "procedimento_id": self.eletro.id})
        self.assertEqual((no_prazo.tipo_valor, no_prazo.valor_associado),
                         ("particular", 100.0))
        self.assertEqual(no_prazo.categoria, "associado_sem_beneficio")
        self.assertEqual(no_prazo.convenio_id, conv_p)

        antigo = self._paciente("Associado antigo")
        self._vinculo(antigo, self.conv_a)
        com_beneficio = self.Linha.create({
            "consulta_id": self._consulta(antigo).id,
            "procedimento_id": self.eletro.id, "quantidade": 2.0})
        self.assertEqual(com_beneficio.categoria, "associado_beneficio")
        self.assertEqual(com_beneficio.convenio_id, self.conv_a)
        self.assertEqual(
            (com_beneficio.total_particular, com_beneficio.total_beneficio,
             com_beneficio.total), (200.0, 130.0, 70.0))

        avulso = self.Linha.create({
            "consulta_id": self._consulta(self._paciente("Avulso")).id,
            "procedimento_id": self.eletro.id})
        self.assertEqual(avulso.categoria, "particular")
        self.assertFalse(avulso.convenio_id)

        # A cobrança gerada pelo plano de tratamento também congela o
        # convênio (o preço vem do orçamento aprovado).
        consulta = self._consulta(antigo)
        plano = self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": antigo.id, "profissional_id": self.prof.id,
            "consulta_id": consulta.id, "company_id": self.empresa.id})
        item = self.env["gz.clinica.plano.tratamento.linha"].create({
            "plano_id": plano.id, "procedimento_id": self.eletro.id,
            "descricao": "Eletro", "quantidade": 1.0,
            "consulta_execucao_id": consulta.id})
        item.executado = True
        cobranca = item.consulta_procedimento_id
        self.assertEqual(cobranca.convenio_id, self.conv_a)
        self.assertEqual(cobranca.categoria, "associado_beneficio")

    # ══════════════════════════════════════════════════════════════════
    # 6. A linha automática conta no teto
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_6_linha_automatica_conta_no_teto(self):
        """Plano com teto de 1 incluído por mês e sem lista de
        procedimentos: a consulta finalizada é o incluído do mês."""
        conv_t = self.env["res.partner"].create({
            "name": "Cooperativa teto (T4)", "is_company": True,
            "is_convenio": True})
        self.Copart.create({
            "convenio_id": conv_t.id,
            "procedimento_id": self.proc_consulta.id,
            "tipo_valor": "incluido"})
        self.Plano.create({
            "name": "Teto mensal (T4)", "convenio_id": conv_t.id,
            "vigencia_inicio": "2020-01-01", "teto_incluidos_mes": 1})
        paciente = self._paciente("Usa o teto")
        self._vinculo(paciente, conv_t)
        consulta = self._em_atendimento(paciente)
        consulta.action_finalizar_atendimento()
        self.assertEqual(consulta.procedimento_ids.tipo_valor, "incluido",
                         "A finalização não lançou o incluído.")
        preco = self.Copart.gz_preco_para(
            paciente, self.proc_consulta, consulta._gz_data_local())
        self.assertEqual(preco["tipo"], "particular")
        self.assertIn("Teto", preco["texto"])

    # ══════════════════════════════════════════════════════════════════
    # 7. Vocabulário
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_7_sem_operadora_nem_glosar(self):
        """Convênio de desconto não tem "operadora" nem "glosa"."""
        sem_carteirinha = self._consulta(
            self._paciente("Sem carteirinha"), convenio_id=self.conv_a.id)
        alerta = sem_carteirinha.gz_convenio_alerta or ""
        self.assertIn("desconto do convênio", alerta)

        # Carteirinha do convênio existe, mas nenhuma vale na data: a
        # recepção escolhe (ou renova) — o outro texto do mesmo alerta.
        inativa = self._paciente("Carteirinha inativa")
        self._vinculo(inativa, self.conv_a, ativo=False)
        escolher = self._consulta(inativa, convenio_id=self.conv_a.id)
        self.assertFalse(escolher.gz_carteirinha_id)
        self.assertIn("Selecione", escolher.gz_convenio_alerta or "")

        textos = [alerta, escolher.gz_convenio_alerta]
        campos = self.Consulta.fields_get(
            ["convenio_id", "gz_carteirinha_id", "gz_convenio_alerta",
             "gz_convenio_conferir"], ["string", "help"])
        campos.update(self.env["res.partner"].fields_get(
            ["is_convenio"], ["string", "help"]))
        campos.update(self.Linha.fields_get(
            ["convenio_id", "categoria"], ["string", "help"]))
        for nome, atributos in campos.items():
            textos += ["%s: %s" % (nome, atributos.get("string") or ""),
                       "%s: %s" % (nome, atributos.get("help") or "")]
        for texto in textos:
            self.assertNotRegex(texto, PROIBIDO)
