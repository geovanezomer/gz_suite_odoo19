# -*- coding: utf-8 -*-
"""Tabela de substâncias, perfis de acesso e as telas novas.

**O que bloqueava a operação** era a tabela de substâncias vazia: o
alerta de alergia existia e nunca disparava, porque os campos
`anam_alergia_*` da triagem não tinham com o que cruzar.

`test_alergia_a_penicilina_pega_amoxicilina` fecha isso — e é o teste
que confirma que a cadeia inteira funciona, do cadastro da triagem até
a prescrição.

**O assistente de perfil** grava os mesmos `res.groups` que a tela
nativa gravaria. `test_nao_mexe_em_grupos_de_fora_da_clinica` protege a
propriedade que mais importa: um assistente que apagasse configuração
alheia seria pior que o trabalho manual que substitui.
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_perfil")
class TestSubstanciasCarregadas(GzClinicaTestCase):
    """A tabela que faz o alerta de alergia funcionar."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Subst = cls.env["gz.clinica.substancia.alergenica"]


    def test_tabela_veio_preenchida(self):
        """Vazia, o alerta existe e nunca dispara."""
        self.assertGreaterEqual(
            self.Subst.search_count([]), 15,
            "A tabela inicial precisa carregar — sem ela os campos de "
            "alergia da triagem não têm com o que cruzar.")

    def test_os_quatro_grupos_da_triagem_estao_cobertos(self):
        """A triagem pergunta quatro. Se um ficar sem substância, aquela
        pergunta vira decorativa."""
        for grupo in ("penicilina", "aine", "anestesico", "latex"):
            self.assertTrue(
                self.Subst.search([("grupo", "=", grupo)]),
                "Grupo '%s' sem substância cadastrada — a pergunta da "
                "triagem não produziria alerta nenhum." % grupo)

    def test_termos_sao_normalizados(self):
        """"Lidocaína" e "lidocaina" precisam casar."""
        lido = self.Subst.search(
            [("name", "ilike", "Lidoca")], limit=1)
        if not lido:
            self.skipTest("Lidocaína não carregada.")
        termos = lido.gz_termos()
        self.assertIn("lidocaina", termos)

    def test_cefalosporina_esta_no_grupo_da_penicilina(self):
        """Reação cruzada: quem é alérgico a penicilina pode reagir a
        cefalosporina. Separar os grupos deixaria o alerta passar."""
        cefa = self.Subst.search(
            [("termos", "ilike", "cefalexina")], limit=1)
        if not cefa:
            self.skipTest("Cefalosporinas não carregadas.")
        self.assertEqual(cefa.grupo, "penicilina")


@tagged("post_install", "-at_install", "gz_perfil")
class TestAlertaComTabelaReal(GzClinicaTestCase):
    """A cadeia completa: triagem → substância → prescrição."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Prescricao = cls.env["gz.clinica.prescricao"]
        cls.Triagem = cls.env["gz.clinica.triagem"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Alergia Real", "is_paciente": True})

    def _com_triagem(self, **alergias):
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "data_hora": fields.Datetime.now(),
            "profissional_id": self._gz_profissional().id,
        })
        self.Triagem.create(dict({"consulta_id": consulta.id}, **alergias))
        return consulta

    def _prescrever(self, medicamento, consulta):
        return self.Prescricao.create({
            "paciente_id": self.paciente.id,
            "consulta_id": consulta.id,
            "profissional_id": self._gz_profissional().id,
            "item_ids": [(0, 0, {"medicamento": medicamento})],
        })

    def test_alergia_a_penicilina_pega_amoxicilina(self):
        """O caso que motivou tudo: dado cadastrado, prescrição sem
        aviso."""
        consulta = self._com_triagem(anam_alergia_penicilina=True)
        p = self._prescrever("Amoxicilina 500mg", consulta)
        self.assertTrue(p.gz_tem_alerta_alergia)

    def test_alergia_a_penicilina_pega_cefalexina(self):
        """Reação cruzada — o alerta precisa cobrir a família."""
        consulta = self._com_triagem(anam_alergia_penicilina=True)
        p = self._prescrever("Cefalexina 500mg", consulta)
        self.assertTrue(p.gz_tem_alerta_alergia)

    def test_alergia_a_dipirona_pega_novalgina(self):
        """Nome comercial, não princípio ativo — é como se prescreve."""
        consulta = self._com_triagem(anam_alergia_dipirona=True)
        p = self._prescrever("Novalgina 1g", consulta)
        self.assertTrue(p.gz_tem_alerta_alergia)

    def test_alergia_a_anestesico_pega_lidocaina(self):
        """Crítico em odontologia."""
        consulta = self._com_triagem(anam_alergia_anestesico=True)
        p = self._prescrever("Lidocaína 2% com vaso", consulta)
        self.assertTrue(p.gz_tem_alerta_alergia)

    def test_medicamento_de_outro_grupo_continua_sem_alerta(self):
        """Alerta que sempre aparece deixa de ser lido."""
        consulta = self._com_triagem(anam_alergia_penicilina=True)
        p = self._prescrever("Omeprazol 20mg", consulta)
        self.assertFalse(p.gz_tem_alerta_alergia)


@tagged("post_install", "-at_install", "gz_perfil")
class TestPerfilAcesso(GzClinicaTestCase):
    """Assistente de perfil.

    Orquestra os `res.groups` nativos. Mecanismo próprio seria segunda
    fonte de verdade — e duas fontes divergem.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Wizard = cls.env["gz.clinica.perfil.acesso.wizard"]
        cls.usuario = cls.env["res.users"].create({
            "name": "Perfil Teste", "login": "gz_perfil_teste",
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id])],
        })

    def _grupo(self, nome):
        return self.env.ref("gz_clinica.%s" % nome)

    def test_aplicar_recepcionista(self):
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "recepcao",
        }).action_aplicar()
        self.assertIn(self._grupo("group_recepcao"), self.usuario.group_ids)

    def test_perfil_combinado_marca_os_dois(self):
        """Numa clínica pequena a mesma pessoa acumula funções — o
        perfil combinado é mais comum que qualquer um isolado."""
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "recepcao_triagem",
        }).action_aplicar()
        self.assertIn(self._grupo("group_recepcao"), self.usuario.group_ids)
        self.assertIn(self._grupo("group_enfermagem"),
                      self.usuario.group_ids)

    def test_substituir_remove_o_papel_anterior(self):
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "recepcao",
        }).action_aplicar()
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "medico",
            "substitui": True,
        }).action_aplicar()
        self.assertNotIn(self._grupo("group_recepcao"),
                         self.usuario.group_ids)
        self.assertIn(self._grupo("group_medico"), self.usuario.group_ids)

    def test_acrescentar_preserva_o_anterior(self):
        """Quando alguém assume função adicional sem perder a antiga."""
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "recepcao",
        }).action_aplicar()
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "enfermagem",
            "substitui": False,
        }).action_aplicar()
        self.assertIn(self._grupo("group_recepcao"), self.usuario.group_ids)
        self.assertIn(self._grupo("group_enfermagem"),
                      self.usuario.group_ids)

    def test_nao_mexe_em_grupos_de_fora_da_clinica(self):
        """A propriedade que mais importa.

        Um assistente que apagasse configuração alheia — vendas,
        estoque, contabilidade — seria pior que o trabalho manual que
        substitui.
        """
        vendas = self.env.ref("base.group_partner_manager",
                              raise_if_not_found=False)
        if not vendas:
            self.skipTest("Grupo de referência não encontrado.")
        self.usuario.sudo().write({"group_ids": [(4, vendas.id)]})
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "medico",
            "substitui": True,
        }).action_aplicar()
        self.assertIn(
            vendas, self.usuario.group_ids,
            "Grupo de fora da clínica não pode ser removido.")

    def test_nao_ha_perfil_de_administrador(self):
        """**Administrador não é papel da clínica.**

        Ele configura o sistema inteiro, vive em `base.group_system`, e
        passa por todas as guardas de ação. Tê-lo nesta lista sugeria
        que fosse um papel entre outros, com escopo limitado à clínica.

        Atribui-se em Configurações → Usuários, onde sempre viveu.
        """
        from odoo.addons.gz_clinica.wizard.perfil_acesso_wizard import PERFIS
        self.assertNotIn("admin", PERFIS)
        self.assertNotIn("admin_medico", PERFIS)

    def test_perfil_clinico_nao_tira_a_administracao(self):
        """Aplicar perfil de médico a um administrador NÃO pode
        removê-lo do grupo de gestão.

        Sem esta garantia, o dono da clínica perderia o acesso
        administrativo ao ganhar o papel de médico — e descobriria
        quando não conseguisse abrir a configuração.
        """
        gestor = self.env.ref("gz_clinica.group_gestor")
        self.usuario.sudo().write({"group_ids": [(4, gestor.id)]})
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "medico",
            "substitui": True,
        }).action_aplicar()
        self.assertIn(gestor, self.usuario.group_ids)
    def test_medico_dentista_marca_os_dois(self):
        """O caso de quem atende nas duas especialidades.

        Este teste era `test_admin_medico_marca_os_dois` e checava
        `group_gestor` — resíduo do perfil "Administrador + Médico",
        que saiu da lista quando administrador deixou de ser papel da
        clínica.

        O script que renomeou o perfil trocou a chamada e NÃO ajustou a
        asserção. O teste então pedia gestor de um perfil que só marca
        papéis clínicos.
        """
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "medico_dentista",
        }).action_aplicar()
        self.assertIn(self._grupo("group_medico"), self.usuario.group_ids)
        self.assertIn(self._grupo("group_dentista"), self.usuario.group_ids)

    def test_previa_mostra_o_que_muda(self):
        """Erro de permissão só se descobre depois — ver antes é mais
        barato que descobrir na segunda-feira."""
        wizard = self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "medico"})
        self.assertIn("prescreve", (wizard.o_que_faz or "").lower())
        self.assertIn("odontologia", (wizard.o_que_nao_faz or "").lower())

    def test_previa_do_medico_avisa_do_que_ele_nao_ve(self):
        """A prévia serve para não surpreender depois.

        O perfil de administrador saiu da lista — administrador não é
        papel da clínica. Sobra avisar o que cada papel clínico NÃO
        alcança.
        """
        wizard = self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "dentista"})
        self.assertIn("consultório médico",
                      (wizard.o_que_nao_faz or "").lower())

    def test_papeis_atuais_sao_mostrados(self):
        self.Wizard.create({
            "user_id": self.usuario.id, "perfil": "dentista",
        }).action_aplicar()
        # `perfil` é required=True — criar sem ele estoura
        # NotNullViolation. `new()` monta o registro em memória, que é
        # o suficiente para ler um `compute` e não toca no banco.
        wizard = self.Wizard.new({"user_id": self.usuario.id})
        self.assertIn("Dentista", wizard.papeis_atuais)


@tagged("post_install", "-at_install", "gz_perfil")
class TestAtalhosNaConsulta(GzClinicaTestCase):
    """Durante o atendimento o contexto já existe."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Atalho", "is_paciente": True})
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Atalho", "is_company": True,
            "is_convenio": True})

    def _consulta(self, com_convenio=False):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "data_hora": fields.Datetime.now(),
            "convenio_id": self.convenio.id if com_convenio else False,
            "profissional_id": self._gz_profissional().id,
        })

    def test_consentimento_abre_preenchido(self):
        acao = self._consulta().action_gz_novo_consentimento()
        ctx = acao["context"]
        self.assertEqual(ctx["default_paciente_id"], self.paciente.id)

    def test_autorizacao_em_consulta_particular_e_recusada(self):
        """Não há convênio a quem solicitar."""
        with self.assertRaises(UserError) as ctx:
            self._consulta().action_gz_nova_autorizacao()
        self.assertIn("particular", str(ctx.exception))

    def test_autorizacao_leva_o_convenio(self):
        acao = self._consulta(com_convenio=True).action_gz_nova_autorizacao()
        self.assertEqual(
            acao["context"]["default_convenio_id"], self.convenio.id)

    def test_contador_do_paciente_conta_termos(self):
        self.env["gz.clinica.consentimento"].create({
            "paciente_id": self.paciente.id, "descricao": "Extração"})
        self.paciente.invalidate_recordset()
        self.assertEqual(self.paciente.gz_consentimento_count, 1)

    def test_consentimento_valido_so_conta_assinado(self):
        """"Tem termo válido?" é a pergunta de antes do procedimento —
        rascunho não responde sim."""
        self.env["gz.clinica.consentimento"].create({
            "paciente_id": self.paciente.id, "descricao": "Rascunho"})
        self.paciente.invalidate_recordset()
        self.assertFalse(self.paciente.gz_consentimento_valido)
