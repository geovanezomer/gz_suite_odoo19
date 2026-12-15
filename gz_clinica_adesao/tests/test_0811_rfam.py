# -*- coding: utf-8 -*-
"""Obra 0811, lote R-FAM — a parte do autoatendimento:

* "Registrar para o gestor" (item 16a; BUG-06; PRD §5-C; PRD-8; O3/O4/O9): o registro com protocolo
  `GES/`, a tarefa aos responsáveis com o prazo escrito (2 dias úteis no dia da unidade), a unidade
  sem responsável indo ao administrador (V4, PRD-1), a mensagem do protocolo (momento
  `protocolo_gestor`) só a contato comprovado e nunca no falecimento nem na separação, o
  falecimento pelo núcleo, a prova imutável e a situação ("Aberto", "Atrasado", "Respondido") lida
  das tarefas;
* "Contratos desta família" (item 15; BUG-05; PRD §5-E, PRD-10): os termos da FAMÍLIA, com o estado
  escrito, e o porquê do "Enviar ao associado" desligado (E5);
* "Fez 18 sem CPF" (item 16b; BUG-07; PRD §7.2): no dia da UNIDADE (a idade máxima saiu: 0512);
* (o "pedido aberto como credencial na junção" saiu no V4: ENG-03, a junção de contato com contrato
  passou a ser só do administrador, no núcleo).

Vermelho no código antigo: nada disto existe (o modelo, os métodos, o gancho): ERRO/FAIL.
"""
from datetime import date, datetime, timedelta

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models.contato import chave_celular
from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, contato_de_teste, \
    marca_do_servidor

from .test_conferencia import _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf

GESTOR = "gz.clinica.registro.gestor"


@tagged("post_install", "-at_install", "gz_up_0811", "gz_clinica_adesao")
class TestRFamAdesao(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()
        cls.gestor = new_test_user(
            cls.env, login="gestor_rfam", name="Gustavo Gestor",
            groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.emp_a.gz_adesao_responsavel_ids = [(6, 0, cls.gestor.ids)]
        cls.emp_b.gz_adesao_responsavel_ids = [(5, 0, 0)]
        for empresa in (cls.emp_a, cls.emp_b):
            empresa.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
            empresa._gz_adesao_mensagens_garantir()

    def _registrar(self, motivo="cobranca", frase="Veio R$ 98 na conta de outubro.", **kw):
        kw.setdefault("vinculo", self.vinc_a)
        return self.env[GESTOR]._gz_registrar(self.emp_a, motivo, frase=frase,
                                              autor=self.recep_a, **kw)

    def _envios(self, momento, pessoa):
        return self.env["gz.clinica.adesao.envio"].sudo().search(
            [("momento", "=", momento), ("partner_id", "=", pessoa.id)])

    def _dependente(self, nome, nascimento, cpf="", vinculo=None, ativo=True):
        vinculo = vinculo or self.vinc_a
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_termos_desligados=marca_do_servidor())
        pessoa = {"nome": nome, "data_nascimento": nascimento, "sexo": "F"}
        if cpf:
            pessoa["cpf"] = cpf
        return Vinculo._gz_incluir_dependentes(vinculo, [pessoa], origem="autoatendimento",
                                               ativo=ativo)

    # ── Registrar para o gestor ────────────────────────────────────────
    def test_protocolo_tarefa_prazo_escrito_e_mensagem(self):
        # sexta-feira 13/11/2026, 09:00 em Brasília → resposta até terça-feira, 17/11
        with freeze_time("2026-11-13 12:00:00"):
            registro = self._registrar(frase="Cobrou <b>em dobro</b>")
            self.assertRegex(registro.name, r"^GES/2026/\d{5}$")
            self.assertEqual(registro.responder_ate, date(2026, 11, 17))
            atividades = registro.activity_ids
            self.assertEqual(atividades.user_id, self.gestor)
            self.assertEqual(atividades.date_deadline, date(2026, 11, 17))
            self.assertIn("terça-feira, 17/11", str(atividades.note))
            self.assertNotIn("<b>em dobro</b>", str(atividades.note), "a frase vai escapada")
            self.assertIn("&lt;b&gt;em dobro", str(atividades.note))
            envio = self._envios("protocolo_gestor", self.titular_a)
            self.assertEqual(len(envio), 1)
            self.assertFalse(envio.adesao_id, "a mensagem é à pessoa, sem pedido")
            self.assertEqual(envio.contexto.get("protocolo"), registro.name)
            self.assertEqual(envio.contexto.get("assunto"), "cobranca")
            self.assertTrue(registro.mensagem_enfileirada)
            self.assertEqual(registro.mensagem, "WhatsApp de Marina", "nunca o número (CD-2)")
            self.assertEqual(registro._gz_situacao(date(2026, 11, 13)),
                             {"texto": "Aberto · resposta até 17/11", "tom": "alerta"})

    def test_unidade_sem_gestor_vai_ao_administrador(self):
        # V4-ADESAO, PRD-1 (conselho V3; dono 09/11 19:04): a unidade sem responsável não recusa
        # mais — o registro vai ao administrador (`_gz_adesao_responsaveis`), e o falecimento
        # suspende as mensagens também nessa unidade. Vermelho no 9bc29f6: UserError "ainda não
        # tem gestor cadastrado" (e `_gz_vai_ao_administrador` não existia).
        admin = self.env.ref("base.user_admin")
        registro = self.env[GESTOR]._gz_registrar(self.emp_b, "cobranca", frase="x",
                                                  autor=self.recep_a, vinculo=self.vinc_b)
        self.assertTrue(self.env[GESTOR]._gz_vai_ao_administrador(self.emp_b))
        self.assertFalse(self.env[GESTOR]._gz_vai_ao_administrador(self.emp_a))
        self.assertEqual(registro.company_id, self.emp_b)
        self.assertEqual(registro.activity_ids.user_id, admin)
        self.assertIn("veio ao administrador", str(registro.activity_ids.note))
        self.assertEqual(len(self._envios("protocolo_gestor", self.titular_b)), 1,
                         "o protocolo sai ao associado como em qualquer unidade")
        # o caso que pesava: o falecimento numa unidade sem responsável
        dep = self._dependente("Rui Falecido Lima", fields.Date.today() - relativedelta(years=40),
                               vinculo=self.vinc_b)
        falecimento = self.env[GESTOR]._gz_registrar(
            self.emp_b, "falecimento", autor=self.recep_a, vinculo=self.vinc_b,
            pessoa=dep.paciente_id, falecimento_data=self.emp_b._gz_hoje() - timedelta(days=1))
        self.assertTrue(dep.paciente_id.gz_msg_suspensa_em, "as mensagens param também aqui")
        self.assertEqual(falecimento.activity_ids.user_id, admin)
        # a unidade COM responsável não muda: a tarefa é dele, sem a nota do administrador
        normal = self._registrar()
        self.assertEqual(normal.activity_ids.user_id, self.gestor)
        self.assertNotIn("veio ao administrador", str(normal.activity_ids.note))

    def test_motivo_e_frase(self):
        with self.assertRaisesRegex(UserError, "Escreva em uma frase"):
            self._registrar("outro", frase="   ")
        with self.assertRaisesRegex(UserError, "Resuma em até 200 letras"):
            self._registrar("outro", frase="x" * 201)
        with self.assertRaisesRegex(UserError, "Escolha o motivo"):
            self._registrar("plano_de_saude")
        self.assertTrue(self._registrar("multa", frase=""), "a frase só é obrigatória em Outro")

    def test_prova_imutavel(self):
        registro = self._registrar()
        with self.assertRaisesRegex(UserError, "não se altera"):
            registro.write({"motivo": "multa"})
        with self.assertRaisesRegex(UserError, "não se altera"):
            registro.sudo().write({"frase": "outra coisa"})
        with self.assertRaisesRegex(UserError, "não se apaga"):
            registro.sudo().unlink()
        with self.assertRaisesRegex(UserError, "nasce só pela Gestão de Contratos"):
            self.env[GESTOR].sudo().create({"company_id": self.emp_a.id, "motivo": "outro"})

    def test_falecimento_pelo_nucleo_sem_mensagem(self):
        dep = self._dependente("Lia Falecida Lima", fields.Date.today() - relativedelta(years=30))
        with self.assertRaisesRegex(UserError, "Escolha quem faleceu"):
            self._registrar("falecimento", frase="")
        ontem = self.emp_a._gz_hoje() - timedelta(days=1)
        registro = self._registrar("falecimento", frase="", pessoa=dep.paciente_id,
                                   falecimento_data=ontem)
        pessoa = dep.paciente_id
        self.assertTrue(pessoa.gz_msg_suspensa_em, "as mensagens da pessoa param na hora (O4)")
        self.assertEqual(pessoa.gz_falecimento_informado, ontem)
        self.assertFalse(pessoa.falecido, "quem confirma é o gestor")
        self.assertEqual(registro.mensagem, "Nenhuma mensagem (falecimento)")
        self.assertFalse(registro.mensagem_enfileirada)
        self.assertFalse(self._envios("protocolo_gestor", self.titular_a), "O3")

    def test_separacao_sem_o_titular_sem_mensagem(self):
        # O9 (dono, 08/11 22:23): só o titular assina a saída; o pedido vira registro
        dep = self._dependente("Clara Adulta Lima", fields.Date.today() - relativedelta(years=25))
        registro = self._registrar("separacao", frase="Separou e quer contrato próprio.",
                                   pessoa=dep.paciente_id)
        self.assertEqual(registro._gz_rotulo(), "Separação sem o titular")
        self.assertEqual(registro.mensagem, "Nenhuma mensagem (separação)")
        self.assertFalse(self._envios("protocolo_gestor", self.titular_a),
                         "nada ao celular do titular antes da hora (PRD-2)")

    def test_sem_contato_comprovado_nao_manda(self):
        contato_de_teste(self.titular_a, phone="(48) 3434-0000")
        registro = self._registrar()
        self.assertEqual(registro.mensagem, "Nenhuma mensagem (sem contato comprovado)")
        self.assertFalse(self._envios("protocolo_gestor", self.titular_a))

    def test_situacao_respondido_e_atrasado(self):
        registro = self._registrar()
        atrasado = registro.responder_ate + timedelta(days=1)
        self.assertEqual(registro._gz_situacao(atrasado)["texto"],
                         "Atrasado desde %s" % atrasado.strftime("%d/%m"))
        registro.activity_ids.with_user(self.gestor).action_feedback(feedback="Liguei.")
        situacao = registro._gz_situacao(atrasado)
        self.assertEqual(situacao["texto"],
                         "Respondido em %s" % fields.Date.today().strftime("%d/%m"))
        self.assertEqual(situacao["tom"], "ok")

    # ── Contratos desta família ────────────────────────────────────────
    def test_termos_da_familia_com_estado_escrito(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, nomes=["Lia Termo Lima"],
                              termo="assinado")
        assinado = pedido.contrato_id
        dep = pedido.vinculo_ids
        pendente = self._termo(self.vinc_a, self.emp_a, dep, estado="em_assinatura")
        cancelado = self._termo(self.vinc_a, self.emp_a, dep, estado="cancelado")
        outra = self._termo(self.vinc_b, self.emp_b, self.env["gz.clinica.paciente.convenio"])
        assinado.sudo().with_context(gz_contrato_interno=True).write(
            {"data_assinatura": fields.Datetime.now() - timedelta(days=3)})
        termos = self.vinc_a._gz_termos_da_familia()
        self.assertIn(assinado, termos)
        self.assertIn(pendente, termos)
        self.assertNotIn(cancelado, termos, "E1: assinados e à espera")
        self.assertNotIn(outra, termos, "nunca termo de outra família")
        self.assertEqual(termos[0], pendente, "o mais recente primeiro")
        self.assertEqual(dep[:1]._gz_termos_da_familia(), termos, "o dependente leva à família")
        self.assertEqual(pedido._gz_termos_da_familia(), termos)
        self.assertEqual(assinado._gz_familia_nome(), "Inclusão de Lia")
        self.assertEqual(assinado._gz_familia_selo(self.emp_a), {"texto": "Vale", "tom": "ok"})
        self.assertRegex(assinado._gz_familia_detalhe(self.emp_a),
                         r"^assinado em \d\d/\d\d/\d{4} no celular$")
        self.assertEqual(pendente._gz_familia_selo(self.emp_a)["texto"], "Esperando assinatura")
        pendente.request_id.sudo().state = "vencido"
        self.assertEqual(pendente._gz_familia_selo(self.emp_a)["texto"], "Não vale mais")
        assinado.sudo().with_context(gz_contrato_interno=True).write(
            {"assinatura_meio": "papel"})
        self.assertTrue(assinado._gz_familia_detalhe(self.emp_a).endswith("em papel"),
                        "PRD-10: o papel é o canal (detalhe), não o selo")
        self.assertEqual(assinado._gz_familia_selo(self.emp_a)["texto"], "Vale")

    def test_enviar_ao_associado_desligado_com_o_porque(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, nomes=["Rui Copia Lima"],
                              termo="assinado")
        termo = pedido.contrato_id.sudo()
        self.assertTrue(termo._gz_familia_copia()["bloqueio"], "sem parte: não vai a ninguém")
        termo.with_context(gz_contrato_interno=True).write({"parte_ids": [(0, 0, {
            "papel": "contratante", "partner_id": self.titular_a.id,
            "nome": self.titular_a.name})]})
        self.assertEqual(termo._gz_familia_copia(),
                         {"pessoa": self.titular_a, "bloqueio": ""})
        self.titular_a._gz_registrar_falecimento(self.emp_a._gz_hoje(), self.recep_a, self.emp_a)
        self.assertEqual(termo._gz_familia_copia()["bloqueio"],
                         "Falecido: baixe e entregue à família.")

    # ── Fez 18 sem CPF ─────────────────────────────────────────────────
    def test_fez_18_sem_cpf_no_dia_da_unidade(self):
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        # 23:30 de 09/11 em Brasília = 02:30 de 10/11 em UTC: vale o dia DA UNIDADE (09/11)
        with freeze_time("2026-11-10 02:30:00"):
            hoje = self.emp_a._gz_hoje()
            self.assertEqual(hoje, date(2026, 11, 9))
            fez_hoje = self._dependente("Pedro Fez Hoje", hoje - relativedelta(years=18))
            amanha = self._dependente("Bia Faz Amanha", hoje - relativedelta(years=18)
                                      + timedelta(days=1))
            com_cpf = self._dependente("Davi Com Cpf", hoje - relativedelta(years=20),
                                       cpf=_cpf("915851260"))
            sem_nasc = self._dependente("Ana Sem Nasc", False)
            inativo = self._dependente("Ivo Saiu", hoje - relativedelta(years=30), ativo=False)
            outra = self._dependente("Gil Outra Unidade", hoje - relativedelta(years=30),
                                     vinculo=self.vinc_b)
            lista = Vinculo._gz_dependentes_sem_cpf_maiores(self.emp_a)
            self.assertIn(fez_hoje, lista)
            for fora in (amanha, com_cpf, sem_nasc, inativo, outra):
                self.assertNotIn(fora, lista, fora.paciente_id.name)
            # obra 0512 (Q48): a idade máxima do plano saiu do sistema (o campo não existe mais)
            self.assertNotIn("idade_max_dependente",
                             self.env["gz.clinica.plano.comercial"]._fields)
            # completar o CPF tira da lista
            fez_hoje.paciente_id.sudo()._gz_completar_cpf(
                _cpf("530175820"), "aW1hZ2Vt", self.recep_a, self.emp_a)
            self.assertNotIn(fez_hoje, Vinculo._gz_dependentes_sem_cpf_maiores(self.emp_a))
        with freeze_time(datetime(2026, 11, 10, 12, 0)):
            self.assertIn(amanha, Vinculo._gz_dependentes_sem_cpf_maiores(self.emp_a))

    # ── rodada de correção 1 da revisão ────────────────────────────────
    def test_prova_sem_o_numero_depois_da_troca(self):
        """Important 1 (CD-2): a prova do registro não guarda o número — depois de uma troca de
        contato, quem não é administrador não acha o número anterior no registro."""
        antigo = "99901-0001"
        registro = self._registrar()
        contato_de_teste(self.titular_a, phone="+55 48 98877-6655")
        lido = str(registro.with_user(self.gestor).read()[0])
        self.assertNotIn(antigo, lido)
        self.assertNotIn("9990100", lido.replace("-", "").replace(" ", ""))

    def test_unidade_e_familia_conferidas_no_modelo(self):
        """Important 2: o modelo recusa unidade e família trocadas, quem quer que chame."""
        Registro = self.env[GESTOR]
        with self.assertRaisesRegex(UserError, "não é desta unidade"):
            Registro._gz_registrar(self.emp_a, "cobranca", frase="x", autor=self.recep_a,
                                   vinculo=self.vinc_b)
        pedido_b = self._pedido(self.titular_b, self.vinc_b, self.emp_b)
        with self.assertRaisesRegex(UserError, "não é desta unidade"):
            Registro._gz_registrar(self.emp_a, "cobranca", frase="x", autor=self.recep_a,
                                   pedido=pedido_b)
        pedido_a = self._pedido(self.titular_a, self.vinc_a, self.emp_a)
        outro = self._gz_paciente("Outro Titular Rfam")
        pedido_a.sudo().titular_id = outro
        with self.assertRaisesRegex(UserError, "não é desta família"):
            Registro._gz_registrar(self.emp_a, "cobranca", frase="x", autor=self.recep_a,
                                   vinculo=self.vinc_a, pedido=pedido_a)
        dep = self._dependente("Dep Rfam Lima", fields.Date.today() - relativedelta(years=10))
        with self.assertRaisesRegex(UserError, "não é desta unidade"):
            Registro._gz_registrar(self.emp_a, "cobranca", frase="x", autor=self.recep_a,
                                   vinculo=dep)
        de_fora = self._dependente("Lu Outra Familia", fields.Date.today()
                                   - relativedelta(years=30), vinculo=self.vinc_b)
        with self.assertRaisesRegex(UserError, "não é desta família"):
            self._registrar("falecimento", frase="", pessoa=de_fora.paciente_id,
                            falecimento_data=fields.Date.today())
        self.assertFalse(de_fora.paciente_id.gz_msg_suspensa_em, "nada calado")
        self.assertFalse(self.env[GESTOR].sudo().search([]), "nada registrado")
        with self.assertRaisesRegex(UserError, "pela família ou pelo pedido"):
            Registro._gz_registrar(self.emp_a, "cobranca", frase="x", autor=self.recep_a)

    def test_mensagem_registrada_uma_vez(self):
        """Important 3: a marcação de para onde foi o protocolo é prova — a segunda não muda."""
        registro = self._registrar()
        self.assertFalse(registro._gz_marcar_mensagem("Nenhuma mensagem (sem contato comprovado)"))
        self.assertEqual(registro.mensagem, "WhatsApp de Marina")
        self.assertTrue(registro.mensagem_enfileirada)

    def test_dois_responsaveis_um_responde(self):
        """Important 4: com 2 responsáveis, a resposta de um vale (Respondido) e fecha a tarefa do
        outro."""
        outro = new_test_user(self.env, login="gestor_rfam_2", name="Olga Gestora",
                              groups="base.group_user,gz_clinica.group_gestor",
                              company_id=self.emp_a.id, company_ids=[(6, 0, self.emp_a.ids)])
        self.emp_a.gz_adesao_responsavel_ids = [(4, outro.id)]
        registro = self._registrar()
        self.assertEqual(len(registro.activity_ids), 2)
        tarde = registro.responder_ate + timedelta(days=3)
        registro.activity_ids.filtered(lambda a: a.user_id == self.gestor).with_user(
            self.gestor).action_feedback(feedback="Liguei.")
        self.assertFalse(registro.activity_ids, "a tarefa da Olga fechou junto")
        self.assertEqual(registro._gz_situacao(tarde)["texto"],
                         "Respondido em %s" % fields.Date.today().strftime("%d/%m"))

    def test_separacao_exige_quem_quer_sair(self):
        """Minor 11: na separação o gestor precisa saber QUEM quer sair."""
        with self.assertRaisesRegex(UserError, "Escolha quem quer sair"):
            self._registrar("separacao", frase="Quer sair.")
        with self.assertRaisesRegex(UserError, "Escolha quem quer sair"):
            self._registrar("separacao", frase="Quer sair.", pessoa=self.titular_a)

    def test_protocolo_desligado_na_unidade_nao_sai(self):
        self.env["gz.clinica.adesao.mensagem"].sudo().search(
            [("company_id", "=", self.emp_a.id), ("momento", "=", "protocolo_gestor")]
        ).write({"ativo": False})
        registro = self._registrar()
        self.assertEqual(registro.mensagem, "Nenhuma mensagem (sem contato comprovado)")
        self.assertFalse(registro.mensagem_enfileirada)

    def test_enviar_ao_associado_os_outros_porques(self):
        """E5 nos ramos que faltavam: número errado, sem celular e a espera de 7 dias."""
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, nomes=["Rui E5 Lima"],
                              termo="assinado")
        termo = pedido.contrato_id.sudo()
        termo.with_context(gz_contrato_interno=True).write({"parte_ids": [(0, 0, {
            "papel": "contratante", "partner_id": self.titular_a.id,
            "nome": self.titular_a.name})]})
        Parceiro = type(self.env["res.partner"])
        self.patch(Parceiro, "_gz_contato_espera_dias",
                   lambda pessoa: {"ultimo_dia": date(2026, 11, 20), "dia_livre": date(2026, 11, 21)})
        self.assertEqual(termo._gz_familia_copia()["bloqueio"],
                         "Contato atualizado há pouco: até 20/11, baixe e entregue impresso.")
        self.patch(Parceiro, "_gz_contato_espera_dias", lambda pessoa: False)
        self.titular_a._gz_adesao_marcar_chaves(acrescentar={chave_celular(self.titular_a.phone)})
        self.assertEqual(termo._gz_familia_copia()["bloqueio"],
                         "Número marcado como errado: atualize o contato ou entregue impresso.")
        self.titular_a._gz_adesao_marcar_chaves(tirar={chave_celular(self.titular_a.phone)})
        contato_de_teste(self.titular_a, phone="(48) 3434-0000")
        self.assertEqual(termo._gz_familia_copia()["bloqueio"],
                         "Sem celular ou e-mail confirmado para mandar a cópia: baixe e entregue "
                         "impressa.")

    def test_fez_18_convenio_sem_unidade_e_falecido(self):
        """Minor 9: o convênio sem unidade entra (como na busca da área); quem faleceu, não."""
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        adulto = fields.Date.today() - relativedelta(years=30)
        vivo = self._dependente("Ana Sem Cpf Viva", adulto)
        morto = self._dependente("Edu Sem Cpf Falecido", adulto)
        morto.paciente_id._gz_registrar_falecimento(self.emp_a._gz_hoje(), self.recep_a, self.emp_a)
        self.coop_a.sudo().convenio_company_id = False
        lista = Vinculo._gz_dependentes_sem_cpf_maiores(self.emp_a)
        self.assertIn(vivo, lista)
        self.assertNotIn(morto, lista)
