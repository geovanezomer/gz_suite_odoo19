# -*- coding: utf-8 -*-
"""FF3 (19/10/2026, entrega 1910b): correções da confirmação de segurança da f2.

* **F2-M1** — marcas de fluxo vindas do cliente. `gz_transferencia` (o caminho de gravação de
  sistema: pula o retroativo, as travas de pessoa/convênio/titularidade, os eventos de entrada e
  saída, a multa e a readesão) e `gz_cancelamento_registrado` (pula a multa) eram lidas do
  CONTEXTO, que numa RPC é do cliente. A recepção desligava um titular por `call_kw` com a marca e a
  família saía sem evento e sem multa (`t_03` b12 do auditor), virava dependente (b05b), trocava a
  pessoa (b06b, b09b) e criava titular sem a adesão (b10). Agora a marca só vale em `sudo`, e fora
  dele é tirada do contexto na entrada (a cascata da família, em `sudo`, levaria a marca forjada).
* **F2-B1** — "aguardando aprovação" só pelo sistema: marcar fora do `sudo` é recusado, e ligar um
  "aguardando" pela mão de uma pessoa pede os nomes (b01–b03g).
* **F2-B2** — a regra olha a PESSOA que passa a ser dependente ativa: o vínculo ativo que vira
  dependente (b04, b04w) e o que troca de pessoa (b07); "já esteve na família" é o histórico DESTA
  pessoa neste vínculo (b08).
* **F2-B3** — a solicitação "convênio" do portal confere a filiação no ambiente de quem aprova
  (`t_04` d).
* **F2-B4 / F2-I1** — o surrogate solto (Cs) é controle (recusado, sem erro 500); uso privado (Co)
  sai; o texto fica na forma composta (NFC).

As gravações de "pessoa" são da RECEPÇÃO (ou do gestor) com o contexto que o cliente mandaria — é
o que a rota `/web/dataset/call_kw` faz (`records.with_context(context)`, sem `sudo`).
Rodar: --test-tags gz_up_ff3
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, docs_da_transferencia, marca_do_servidor
from ..models.paciente_filiacao import filiacao_limpa, tem_controle

MAE, PAI = "Maria Aparecida Souza", "José Carlos Souza"
FILIACAO = r"Para incluir %s como dependente, preencha \"Nome da mãe\" e \"Nome do pai\""
AGUARDANDO = r"\"Aguardando aprovação\" é marcado só pelo autoatendimento"


class _Familia(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # FL1 (20/10/2026): os dois nomes passaram a ser opcionais, salvo na unidade que liga "Nome
        # dos pais obrigatório"; este teste confere a 1910b, com a chave LIGADA em todas as empresas.
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": True})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Marcas (ff3)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (ff3)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "multa_percentual": 100.0,
            "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="ff3_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        # O gestor da clínica gere os contatos (a nota no cadastro que a saída arquiva).
        cls.gestor = new_test_user(
            cls.env, login="ff3_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular Marcas FF3", vat="529.982.247-25")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FF3",
            "data_adesao": self.hoje - relativedelta(months=3)})
        # A multa exige aceite registrado (23/09/2026): como a recepção faz.
        self.v_tit.gz_registrar_aceite("presencial", "termo de teste FF3")

    def _pessoa(self, nome, com_nomes=False, **extra):
        if com_nomes:
            extra.update(gz_nome_mae=MAE, gz_nome_pai=PAI)
        return self._gz_paciente(nome, **extra)

    def _linha(self, **extra):
        return dict({"convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
                     "titular_id": self.titular.id, "numero_identificacao": "UC-FF3"}, **extra)

    def _dep(self, nome, com_nomes=True, **extra):
        """Dependente incluído pelo sistema (o dado de antes, com inclusão no histórico)."""
        return self.Vinculo.create(self._linha(
            paciente_id=self._pessoa(nome, com_nomes=com_nomes).id, **extra))

    def _legado(self, pessoa, titular=False, ativo=True):
        """Vínculo de ANTES do histórico (sem evento nenhum), como a base de produção tem: o
        caminho de sistema (`sudo` + `gz_transferencia`) cria sem eventos."""
        vals = {"paciente_id": pessoa.id, "convenio_id": self.convenio.id, "ativo": ativo}
        if titular:
            vals.update(tipo_titularidade="titular", numero_identificacao="UC-LEG-%s" % pessoa.id)
        else:
            vals.update(self._linha())
        vinculo = self.Vinculo.sudo().with_context(gz_transferencia=marca_do_servidor()).create(vals)
        vinculo = self.Vinculo.browse(vinculo.id)
        self.assertFalse(self._eventos(vinculo), "o legado nasce sem histórico")
        return vinculo

    def _eventos(self, vinculo):
        return self.Evento.search([("vinculo_id", "in", vinculo.ids)], order="id").mapped("tipo")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff3")
class TestMarcasDeFluxoSoDoServidor(_Familia):
    """F2-M1: a marca forjada pela RPC não desliga nenhuma regra do vínculo."""

    def test_b12_titular_desligado_com_gz_transferencia_forjado_registra_a_saida(self):
        """O b12 do auditor: sem a marca, "cancelamento" + multa no titular e "exclusão" do
        dependente; com `gz_transferencia` forjado, a família saía sem evento nenhum."""
        dep = self._dep("Dependente B12 Souza")
        self.v_tit.with_user(self.recepcao).with_context(gz_transferencia=True).write(
            {"ativo": False})
        self.assertFalse(self.v_tit.ativo)
        self.assertFalse(dep.ativo, "a cascata leva o dependente")
        eventos = self._eventos(self.v_tit)
        self.assertEqual(eventos.count("cancelamento"), 1, eventos)
        self.assertEqual(eventos.count("multa"), 1, "a multa é calculada e registrada")
        self.assertIn("exclusao", self._eventos(dep),
                      "a marca forjada não passa para a cascata, que corre em sudo")

    def test_b12_gz_cancelamento_registrado_forjado_nao_pula_a_multa(self):
        self.v_tit.with_user(self.recepcao).with_context(gz_cancelamento_registrado=True).write(
            {"ativo": False})
        eventos = self._eventos(self.v_tit)
        self.assertEqual(eventos.count("cancelamento"), 1, eventos)
        self.assertEqual(eventos.count("multa"), 1, eventos)

    def test_b05b_titular_com_historico_nao_vira_dependente_pelo_contexto(self):
        outro = self._pessoa("Outro Titular B05 Souza")
        v_outro = self.Vinculo.create({"paciente_id": outro.id, "convenio_id": self.convenio.id,
                                       "numero_identificacao": "UC-FF3-B05"})
        self.assertIn("adesao", self._eventos(v_outro))
        with self.assertRaisesRegex(UserError, "não muda por edição"):
            v_outro.with_user(self.recepcao).with_context(gz_transferencia=True).write({
                "tipo_titularidade": "dependente", "titular_id": self.titular.id,
                "numero_identificacao": "UC-FF3"})
        self.assertEqual(v_outro.tipo_titularidade, "titular")

    def test_b06b_troca_de_pessoa_pelo_contexto_e_recusada(self):
        dep = self._dep("Dependente B06 Souza")
        intrusa = self._pessoa("Intrusa B06 Souza")
        with self.assertRaisesRegex(UserError, "Não se troca a pessoa"):
            dep.with_user(self.recepcao).with_context(gz_transferencia=True).write(
                {"paciente_id": intrusa.id})
        # b09b: o mesmo pela ficha da intrusa, puxando o vínculo de outro (`Command.link`).
        with self.assertRaisesRegex(UserError, "Não se troca a pessoa"):
            intrusa.with_user(self.recepcao).with_context(gz_transferencia=True).write(
                {"convenio_ids": [Command.link(dep.id)]})
        self.assertNotEqual(dep.paciente_id, intrusa)

    def test_b10_criar_com_o_contexto_registra_a_adesao(self):
        """b10: o titular criado com a marca nascia sem histórico — e, sem histórico, virava
        dependente por edição sem trava."""
        pessoa = self._pessoa("Titular B10 Souza")
        vinculo = self.Vinculo.with_user(self.recepcao).with_context(gz_transferencia=True).create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FF3-B10"})
        self.assertIn("adesao", self._eventos(vinculo))
        self.assertTrue(vinculo.sudo().data_inicio_contrato)
        with self.assertRaisesRegex(UserError, "não muda por edição"):
            vinculo.with_user(self.recepcao).write({
                "tipo_titularidade": "dependente", "titular_id": self.titular.id,
                "numero_identificacao": "UC-FF3"})

    def test_retroativo_pelo_contexto_e_recusado(self):
        """O retroativo é do administrador do sistema — a marca forjada não o contorna."""
        with self.assertRaisesRegex(UserError, "Adesão com data passada"):
            self.v_tit.with_user(self.recepcao).with_context(gz_transferencia=True).write(
                {"data_adesao": self.hoje - relativedelta(years=1)})

    # ── guardas: os caminhos de dentro continuam iguais ────────────────────
    def test_cancelar_contrato_pela_tela_registra_uma_vez(self):
        """O assistente "Cancelar contrato" (recepção): a marca agora só vale em `sudo` — e o
        cancelamento grava em `sudo` depois de conferir o papel e o acesso, sem multa em dobro."""
        dep = self._dep("Dependente Cancelar Souza")
        assistente = self.env["gz.clinica.contrato.cancelar.wizard"].with_user(
            self.recepcao).create({"vinculo_id": self.v_tit.id, "motivo": "Mudou de cidade"})
        self.assertGreater(assistente.multa, 0)
        assistente.action_confirmar()
        eventos = self._eventos(self.v_tit)
        self.assertEqual(eventos.count("cancelamento"), 1, eventos)
        self.assertEqual(eventos.count("multa"), 1, eventos)
        self.assertFalse(dep.ativo)
        self.assertEqual(self._eventos(dep).count("exclusao"), 1)

    def test_transferencia_de_titularidade_pela_tela_continua_igual(self):
        esposa = self._dep("Esposa Herdeira Souza")
        filho = self._dep("Filho Fica Souza")
        antes = {v.id: self._eventos(v) for v in (self.v_tit, esposa, filho)}
        # O2B (D7): transferir é do gestor, com o motivo tipificado e os documentos
        self.env["gz.clinica.contrato.transferir.wizard"].with_user(self.gestor).create(dict({
            "vinculo_id": self.v_tit.id, "novo_id": esposa.id, "antigo_fica": "sai",
            "motivo": "Falecimento"}, **docs_da_transferencia())).action_confirmar()
        self.assertEqual(esposa.tipo_titularidade, "titular")
        self.assertTrue(esposa.ativo)
        self.assertEqual(filho.titular_id, esposa.paciente_id)
        self.assertTrue(filho.ativo)
        self.assertFalse(self.v_tit.ativo)
        # sem cancelamento, multa ou entrada; o antigo SAI (exclusão que não gasta troca, N4) e o
        # novo titular tem o aceite (assinou antes)
        depois = {self.v_tit.id: ["transferencia", "exclusao"],
                  esposa.id: ["transferencia", "aceite"], filho.id: ["transferencia"]}
        for vinculo in (self.v_tit, esposa, filho):
            self.assertEqual(self._eventos(vinculo), antes[vinculo.id] + depois[vinculo.id])

    def test_remessa_desativa_pelo_botao(self):
        """A remessa da cooperativa (gestor): o dependente cancelado sai com a saída no histórico
        (a marca da remessa grava em `sudo` depois de conferir o acesso); o titular, pelo
        cancelamento do contrato, com a multa uma vez."""
        dep = self._dep("Dependente Remessa Souza")
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.convenio.id, "competencia": "2026-10"})
        Linha = self.env["gz.clinica.convenio.remessa.linha"]
        linha_dep = Linha.create({"remessa_id": remessa.id, "nome": dep.paciente_id.name,
                                  "situacao": "cancelado", "carteirinha_id": dep.id})
        # O botão é de quem altera a linha (o gestor): a recepção, que só lê a remessa, é recusada
        # pela RPC antes do `sudo` — e nada muda.
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            linha_dep.with_user(self.recepcao).action_gz_desativar_carteirinha()
        self.assertTrue(dep.ativo)
        linha_dep.with_user(self.gestor).action_gz_desativar_carteirinha()
        self.assertFalse(dep.ativo)
        self.assertTrue(linha_dep.resolvida)
        saida = self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "exclusao")])
        self.assertEqual(len(saida), 1)
        self.assertIn("Cancelado pela cooperativa", saida.motivo)
        linha_tit = Linha.create({"remessa_id": remessa.id, "nome": self.titular.name,
                                  "situacao": "cancelado", "carteirinha_id": self.v_tit.id})
        linha_tit.with_user(self.gestor).action_gz_desativar_carteirinha()
        eventos = self._eventos(self.v_tit)
        self.assertFalse(self.v_tit.ativo)
        self.assertEqual(eventos.count("cancelamento"), 1, eventos)
        self.assertEqual(eventos.count("multa"), 1, eventos)

    def test_caminho_de_sistema_em_sudo_continua(self):
        """Quem marca de dentro grava em `sudo`: a marca vale (o legado sem histórico, a readesão
        e a troca de plano usam o mesmo caminho)."""
        pessoa = self._pessoa("Legado Sistema Souza")
        self._legado(pessoa)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff3")
class TestFiliacaoEmTodoCaminho(_Familia):
    """F2-B1, F2-B2 e F2-B3: a filiação do dependente que ENTRA, por qualquer caminho de pessoa."""

    # ── F2-B1: "aguardando aprovação" só pelo sistema ─────────────────────
    def test_aguardando_so_pelo_sistema(self):
        Vinculo = self.Vinculo.with_user(self.recepcao)
        pessoa = self._pessoa("Aguardando Forjado Souza")
        with self.assertRaisesRegex(ValidationError, AGUARDANDO):            # b01
            Vinculo.create(self._linha(paciente_id=pessoa.id, ativo=False,
                                       aguardando_aprovacao=True))
        with self.assertRaisesRegex(ValidationError, AGUARDANDO):            # b02
            Vinculo.with_context(default_aguardando_aprovacao=True).create(
                self._linha(paciente_id=pessoa.id, ativo=False))
        desligado = self.Vinculo.create(self._linha(paciente_id=pessoa.id, ativo=False))
        for usuario in (self.recepcao, self.gestor):                         # b03, b03g
            with self.subTest(usuario=usuario.login), \
                    self.assertRaisesRegex(ValidationError, AGUARDANDO):
                desligado.with_user(usuario).write({"aguardando_aprovacao": True})
        self.assertFalse(desligado.aguardando_aprovacao)
        # b02b: o `ir.default` do PRÓPRIO usuário — pelo vínculo e pela ficha.
        self.env["ir.default"].with_user(self.recepcao).set(
            "gz.clinica.paciente.convenio", "aguardando_aprovacao", True, user_id=True)
        with self.assertRaisesRegex(ValidationError, AGUARDANDO):
            Vinculo.create(self._linha(paciente_id=pessoa.id, ativo=False))
        with self.assertRaisesRegex(ValidationError, AGUARDANDO):
            self.env["res.partner"].with_user(self.recepcao).create({
                "name": "Ficha Aguardando Souza", "is_paciente": True,
                "convenio_ids": [Command.create(self._linha(ativo=False))]})
        self.assertFalse(self.Vinculo.with_context(active_test=False).search(
            [("aguardando_aprovacao", "=", True), ("titular_id", "=", self.titular.id)]))

    def test_aguardando_ligado_por_pessoa_pede_os_nomes(self):
        """O "aguardando" de verdade (marcado pelo sistema) não livra quem liga pela recepção: só
        a aprovação, que corre em `sudo`."""
        pedido = self.Vinculo.sudo()._gz_incluir_dependentes(self.v_tit, [{
            "nome": "Pietra Aguardando Souza", "data_nascimento": "2018-08-08"}],
            origem="autoatendimento", ativo=False)
        self.assertTrue(pedido.aguardando_aprovacao, "o sistema marca")
        with self.assertRaisesRegex(ValidationError, FILIACAO % "Pietra Aguardando Souza"):
            pedido.with_user(self.recepcao).write({"ativo": True, "aguardando_aprovacao": False})
        self.assertFalse(pedido.ativo)
        self.assertFalse(self._eventos(pedido))
        # A aprovação (o caminho do `gz_clinica_adesao`, em `sudo`): o pedido de antes, sem os
        # nomes, continua aprovável.
        pedido.sudo().write({"ativo": True, "aguardando_aprovacao": False})
        self.assertTrue(pedido.ativo)
        self.assertIn("inclusao", self._eventos(pedido))

    # ── F2-B2: o vínculo ativo que vira dependente ou troca de pessoa ─────
    def test_b04_titular_legado_vira_dependente_pede_os_nomes(self):
        pessoa = self._pessoa("Titular Legado Souza")
        legado = self._legado(pessoa, titular=True)
        mudar = {"tipo_titularidade": "dependente", "titular_id": self.titular.id,
                 "numero_identificacao": "UC-FF3"}
        with self.assertRaisesRegex(ValidationError, FILIACAO % "Titular Legado Souza"):
            legado.with_user(self.recepcao).write(mudar)
        # b04w: pela ficha (a coluna "Titularidade" da aba Convênio é editável).
        with self.assertRaisesRegex(ValidationError, FILIACAO % "Titular Legado Souza"):
            pessoa.with_user(self.recepcao).write(
                {"convenio_ids": [Command.update(legado.id, mudar)]})
        self.assertEqual(legado.tipo_titularidade, "titular")
        # Com os dois nomes (na mesma gravação da ficha): passa.
        pessoa.with_user(self.recepcao).write({
            "gz_nome_mae": MAE, "gz_nome_pai": PAI,
            "convenio_ids": [Command.update(legado.id, mudar)]})
        self.assertEqual(legado.tipo_titularidade, "dependente")
        self.assertTrue(legado.ativo)

    def test_b07_troca_de_pessoa_em_dependente_legado_pede_os_nomes_da_nova(self):
        antiga = self._pessoa("Antiga Legado Souza", com_nomes=True)
        legado = self._legado(antiga)
        nova = self._pessoa("Nova Sem Nomes Souza")
        with self.assertRaisesRegex(ValidationError, FILIACAO % "Nova Sem Nomes Souza"):
            legado.with_user(self.recepcao).write({"paciente_id": nova.id})
        self.assertEqual(legado.paciente_id, antiga)
        completa = self._pessoa("Nova Com Nomes Souza", com_nomes=True)
        legado.with_user(self.recepcao).write({"paciente_id": completa.id})
        self.assertEqual(legado.paciente_id, completa)

    def test_b08_ja_esteve_na_familia_e_da_pessoa(self):
        """O histórico de A no vínculo não serve a B: o vínculo desligado com a inclusão e a saída
        de A passa para B (aqui pelo caminho de sistema — por RPC a marca já não vale) e B, ao ser
        religado pela recepção, precisa dos nomes."""
        vinculo = self._dep("Ana Historico Souza")
        vinculo.write({"ativo": False})
        self.assertEqual(self._eventos(vinculo), ["inclusao", "exclusao"])
        bruno = self._pessoa("Bruno Sem Historico Souza")
        vinculo.sudo().with_context(gz_transferencia=marca_do_servidor()).write({"paciente_id": bruno.id})
        with self.assertRaisesRegex(ValidationError, FILIACAO % "Bruno Sem Historico Souza"):
            vinculo.with_user(self.recepcao).write({"ativo": True})
        self.assertFalse(vinculo.ativo)

    def test_quem_ja_e_dependente_ativo_continua_livre(self):
        """Mudar de família, corrigir a UC e religar quem já esteve no vínculo não pedem os nomes
        (o dependente antigo não é bloqueado)."""
        antigo = self._dep("Antigo Livre Souza", com_nomes=False)
        outro = self._pessoa("Outro Titular Livre Souza", vat="111.444.777-35")
        self.Vinculo.create({"paciente_id": outro.id, "convenio_id": self.convenio.id,
                             "numero_identificacao": "UC-FF3-O"})
        pela_recepcao = antigo.with_user(self.recepcao)
        pela_recepcao.write({"titular_id": outro.id, "numero_identificacao": "UC-FF3-O"})
        pela_recepcao.write({"ativo": True, "tipo_titularidade": "dependente"})   # nada muda
        pela_recepcao.write({"ativo": False})
        pela_recepcao.write({"ativo": True})
        self.assertTrue(antigo.ativo)
        self.assertEqual(antigo.titular_id, outro)
        self.assertFalse(antigo.paciente_id.gz_nome_mae)

    # ── F2-B3: a solicitação "convênio" do portal ──────────────────────────
    def _solicitacao(self, pessoa):
        return self.env["gz.clinica.solicitacao.cadastro"].sudo().create({
            "paciente_id": pessoa.id, "solicitante_id": self.titular.id, "tipo": "convenio",
            "convenio_id": self.convenio.id, "numero_identificacao": "UC-FF3"})

    def test_solicitacao_convenio_do_portal_nao_religa_vinculo_existente(self):
        """Onda 1 (P1, ODO-2): a solicitação "convênio" do portal não religa mais o vínculo que já
        existe (nem com os dois nomes): vira o aviso à recepção, com o caminho ("Editar contrato"
        do titular, com o termo de inclusão). Antes religava em `sudo` (aqui a filiação era a
        trava que sobrava)."""
        alvo = self._pessoa("Alvo Solicitacao Souza")
        vinculo = self.Vinculo.with_user(self.recepcao).create(
            self._linha(paciente_id=alvo.id, ativo=False))         # desligado, nunca incluído
        solicitacao = self._solicitacao(alvo)
        for nomes in (False, True):
            if nomes:
                alvo.write({"gz_nome_mae": MAE, "gz_nome_pai": PAI})
            with self.subTest(nomes=nomes), self.assertRaisesRegex(UserError, "Editar contrato"):
                solicitacao.with_user(self.recepcao).action_aprovar()
            self.assertFalse(vinculo.ativo)
            self.assertEqual(solicitacao.estado, "pendente")
            self.assertFalse(self._eventos(vinculo))

    def test_solicitacao_convenio_de_quem_ja_esteve_na_familia_vira_aviso(self):
        antigo = self._dep("Antigo Solicitacao Souza", com_nomes=False)
        antigo.write({"ativo": False})
        solicitacao = self._solicitacao(antigo.paciente_id)
        with self.assertRaisesRegex(UserError, "Editar contrato"):
            solicitacao.with_user(self.recepcao).action_aprovar()
        self.assertFalse(antigo.ativo)
        self.assertEqual(solicitacao.estado, "pendente")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff3")
class TestTextoFF3(GzClinicaTestCase):
    """F2-B4 (surrogate) e F2-I1 (uso privado, NFC) na regra de texto e na ficha."""

    SURROGATE = chr(0xD800)
    USO_PRIVADO = (chr(0xE000), chr(0xF8FF), chr(0xF0001), chr(0x10FFFD))
    ACENTO_AGUDO = chr(0x0301)          # combinante

    def test_surrogate_e_recusado_como_controle_sem_erro_500(self):
        pessoa = self._gz_paciente("Surrogate Ficha FF3")
        # Em g1/f2 o valor ficava no cache e o INSERT caía: a limpeza não deixa o resto do teste
        # tentar gravá-lo de novo.
        self.addCleanup(self.env.invalidate_all, flush=False)
        for campo, mensagem in (("gz_nome_mae", "Confira o nome da mãe."),
                                ("gz_nome_pai", "Confira o nome do pai.")):
            with self.subTest(campo=campo):
                with self.assertRaises(ValidationError) as erro:
                    pessoa.write({campo: "Maria %s Silva" % self.SURROGATE})
                    self.env.flush_all()          # g1/f2: o INSERT caía (UnicodeEncodeError)
                self.assertEqual(str(erro.exception), mensagem, "a recusa não ecoa o valor")
        self.assertTrue(tem_controle("Maria%sSilva" % self.SURROGATE))

    def test_uso_privado_sai_e_o_texto_fica_composto(self):
        pessoa = self._gz_paciente("Uso Privado FF3")
        for valor, gravado in (
                ("Maria%s Silva" % self.USO_PRIVADO[0], "Maria Silva"),
                ("%sMaria Silva%s" % (self.USO_PRIVADO[2], self.USO_PRIVADO[3]), "Maria Silva"),
                ("".join(self.USO_PRIVADO), False),                  # só uso privado = vazio
                ("Jose%s da Silva" % self.ACENTO_AGUDO, "Jos%s da Silva" % chr(0xE9)),
                ("Conceic%sa%so" % (chr(0x0327), chr(0x0303)), "Concei%s%so" % (chr(0xE7), chr(0xE3)))):
            with self.subTest(valor=ascii(valor)):
                pessoa.write({"gz_nome_mae": valor})
                self.assertEqual(pessoa.gz_nome_mae, gravado)
        self.assertEqual(filiacao_limpa("Ana%s Lima" % self.USO_PRIVADO[1]), "Ana Lima")
