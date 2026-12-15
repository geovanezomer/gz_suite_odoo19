# -*- coding: utf-8 -*-
"""FF2 (19/10/2026, entrega 1910b): a filiação do dependente NOVO é conferida no VÍNCULO.

F1-B1 da auditoria funcional da 1910b: a trava da f1 lia o comando da aba Convênio da ficha (linha
NOVA e ATIVA). Duas portas ficavam abertas — a linha criada DESLIGADA e religada depois, e o vínculo
gravado direto no modelo (RPC, importação) — e a pessoa entrava ATIVA na família, e no termo, sem os
nomes. Decisão (f2): a regra mora no vínculo (`gz.clinica.paciente.convenio`, create e write), antes
do INSERT: o vínculo de dependente que fica ATIVO pela primeira vez (sem inclusão nem saída no
histórico imutável) exige "Nome da mãe" e "Nome do pai" no cadastro. Livres: religar quem já esteve
na família, mudar de família, a transferência e a aprovação do autoatendimento.

As gravações são da RECEPÇÃO (usuário da tela, como a RPC e a importação): o código do sistema em
`sudo` não é barrado aqui (ver `inclusao_dependentes.py`).

Vermelhos contra `g1`: religar a linha desligada, criar o vínculo direto e importar passavam.
Rodar: --test-tags gz_up_ff2
"""
from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, docs_da_transferencia, marca_do_servidor

MAE, PAI = "Maria Aparecida Souza", "José Carlos Souza"
RECUSA = r"Para incluir %s como dependente, preencha \"Nome da mãe\" e \"Nome do pai\".*falta: %s"


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff2")
class TestFiliacaoNoVinculo(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # FL1 (20/10/2026): os dois nomes passaram a ser opcionais, salvo na unidade que liga "Nome
        # dos pais obrigatório"; este teste confere a 1910b, com a chave LIGADA em todas as empresas.
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": True})
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Filiação (ff2)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.titular = cls._gz_paciente("Titular Filiação FF2", vat="529.982.247-25")
        cls.v_titular = cls.Vinculo.create({
            "paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "CART-FF2"})
        cls.recepcao = new_test_user(
            cls.env, login="ff2_recepcao_filiacao",
            groups="base.group_user,gz_clinica.group_recepcao")

    def _linha(self, **extra):
        return dict({"convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
                     "titular_id": self.titular.id, "numero_identificacao": "CART-FF2"}, **extra)

    def _vinculos_de(self, pessoa):
        return self.Vinculo.search([("paciente_id", "=", pessoa.id)])

    def _eventos(self, vinculo):
        return self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", vinculo.id)]).mapped("tipo")

    # ── as portas que ficavam abertas (vermelhos) ────────────────────────────
    def test_linha_criada_desligada_e_religada_sem_os_nomes_e_recusada(self):
        """O cenário do auditor (Elisa): paciente novo + linha de dependente DESLIGADA → aceita; ao
        religar a linha na ficha, sem os nomes → recusado, antes de gravar. A ficha manda, ao
        salvar, o comando da linha (`Command.update` com "Ativo") — é o que se grava aqui (o
        `Form` da recepção não abre a ficha em `g1`: OBS-1, `gz_clinica_adesao`)."""
        Partner = self.env["res.partner"].with_user(self.recepcao)
        elisa = Partner.create({"name": "Elisa Desligada Souza", "is_paciente": True,
                                "convenio_ids": [Command.create(self._linha(ativo=False))]})
        vinculo = self._vinculos_de(elisa)
        self.assertFalse(vinculo.ativo, "criar desligada continua livre (é histórico)")
        with self.assertRaises(ValidationError) as erro:
            elisa.write({"convenio_ids": [Command.update(vinculo.id, {"ativo": True})]})
        self.assertRegex(str(erro.exception),
                         RECUSA % ("Elisa Desligada Souza", "nome da mãe e nome do pai"))
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo, "nada foi gravado")
        self.assertFalse(self._eventos(vinculo), "nem a inclusão, nem as regras do plano")
        # Pelo vínculo direto (RPC), o mesmo — também marcando "aguardando aprovação" na MESMA
        # gravação: o que livra a aprovação é o ESTADO do vínculo antes de gravar.
        for vals in ({"ativo": True}, {"ativo": True, "aguardando_aprovacao": True}):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                vinculo.with_user(self.recepcao).write(vals)
        # Com os dois nomes NA MESMA gravação (a ficha grava o paciente antes das linhas): entra.
        elisa.write({"gz_nome_mae": MAE, "gz_nome_pai": PAI,
                     "convenio_ids": [Command.update(vinculo.id, {"ativo": True})]})
        self.assertTrue(vinculo.ativo)
        self.assertIn("inclusao", self._eventos(vinculo))

    def test_vinculo_criado_direto_no_modelo_sem_os_nomes_e_recusado(self):
        """O cenário do auditor (Fábio): o vínculo gravado direto no modelo — RPC e importação —,
        sem a tela (as listas do vínculo têm `create="0"`)."""
        fabio = self._gz_paciente("Fábio Direto Souza", data_nascimento="2016-03-03")
        Vinculo = self.Vinculo.with_user(self.recepcao)
        with self.assertRaises(ValidationError) as erro:
            Vinculo.create(self._linha(paciente_id=fabio.id))
        self.assertRegex(str(erro.exception),
                         RECUSA % ("Fábio Direto Souza", "nome da mãe e nome do pai"))
        self.assertFalse(self._vinculos_de(fabio))
        # Importação: desde a correção 2 da obra 0512 (Q63, D3) a planilha de família é recusada
        # antes de qualquer gravação — a linha volta com a mensagem da importação proibida.
        fabio.gz_nome_mae = MAE                         # só a mãe
        resultado = Vinculo.with_context(import_file=True).load(
            ["paciente_id/.id", "convenio_id/.id", "tipo_titularidade", "titular_id/.id",
             "numero_identificacao"],
            [[str(fabio.id), str(self.convenio.id), "dependente", str(self.titular.id),
              "CART-FF2"]])
        self.assertFalse(resultado["ids"])
        mensagens = " ".join(m["message"] for m in resultado["messages"])
        self.assertIn("não se importam por planilha", mensagens)
        self.assertNotIn(MAE, mensagens, "a recusa nunca traz o valor")
        self.assertFalse(self._vinculos_de(fabio))

    def test_padrao_do_proprio_usuario_nao_contorna(self):
        """G1-B1 da auditoria de segurança (`t_15` f): um `ir.default` do PRÓPRIO usuário para
        "Titularidade" = dependente — a linha vem sem o tipo e nasce dependente pelo padrão. A
        conferência lê o padrão como o `create` (`default_get`)."""
        self.env["ir.default"].with_user(self.recepcao).set(
            "gz.clinica.paciente.convenio", "tipo_titularidade", "dependente", user_id=True)
        sem_tipo = {k: v for k, v in self._linha().items() if k != "tipo_titularidade"}
        with self.assertRaises(ValidationError) as erro:
            self.env["res.partner"].with_user(self.recepcao).create({
                "name": "Bal Padrão Souza", "is_paciente": True,
                "convenio_ids": [Command.create(sem_tipo)]})
        self.assertRegex(str(erro.exception),
                         RECUSA % ("Bal Padrão Souza", "nome da mãe e nome do pai"))
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Bal Padrão Souza")]))
        pelo_rpc = self._gz_paciente("Bal Padrão Rpc")
        with self.assertRaises(ValidationError):
            self.Vinculo.with_user(self.recepcao).create(dict(sem_tipo, paciente_id=pelo_rpc.id))
        self.assertFalse(self._vinculos_de(pelo_rpc))

    # ── o que continua livre (guardas) ───────────────────────────────────────
    def test_com_os_dois_nomes_passa(self):
        heitor = self._gz_paciente("Heitor Completo Souza", gz_nome_mae=MAE, gz_nome_pai=PAI)
        vinculo = self.Vinculo.with_user(self.recepcao).create(self._linha(paciente_id=heitor.id))
        self.assertTrue(vinculo.ativo)
        self.assertIn("inclusao", self._eventos(vinculo))

    def test_titular_sem_os_nomes_passa(self):
        bento = self._gz_paciente("Bento Titular Souza")
        vinculo = self.Vinculo.with_user(self.recepcao).create({
            "paciente_id": bento.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "CART-FF2-T"})
        self.assertTrue(vinculo.ativo)
        self.assertEqual(vinculo.tipo_titularidade, "titular")

    def test_dependente_antigo_desligado_religado_e_mudando_de_familia_passa(self):
        """Quem JÁ esteve na família (inclusão no histórico — cadastrado antes da 1910b, sem os
        nomes) é desligado, religado e muda de família sem que a recepção precise dos nomes."""
        iracema = self._gz_paciente("Iracema Antiga Souza", data_nascimento="2011-01-01")
        antigo = self.Vinculo.create(self._linha(paciente_id=iracema.id))   # o dado de antes
        self.assertIn("inclusao", self._eventos(antigo))
        pela_recepcao = antigo.with_user(self.recepcao)
        pela_recepcao.write({"ativo": False})
        pela_recepcao.write({"ativo": True})
        self.assertTrue(antigo.ativo)
        outro = self._gz_paciente("Outro Titular Souza", vat="111.444.777-35")
        self.Vinculo.create({"paciente_id": outro.id, "convenio_id": self.convenio.id,
                             "numero_identificacao": "CART-FF2-O"})
        pela_recepcao.write({"titular_id": outro.id})
        self.assertEqual(antigo.titular_id, outro)
        self.assertFalse(iracema.gz_nome_mae)

    def test_vinculo_anterior_ao_historico_religa(self):
        """O vínculo de antes do histórico (sem a inclusão registrada) ganha a SAÍDA ao ser
        desligado — e a saída prova que ele esteve ativo: religar passa."""
        caio = self._gz_paciente("Caio Legado Souza")
        legado = self.Vinculo.browse(self.Vinculo.with_context(gz_transferencia=marca_do_servidor()).create(
            self._linha(paciente_id=caio.id)).id)          # sem o contexto daqui em diante
        self.assertFalse(self._eventos(legado), "como o dado de antes do histórico")
        legado.with_user(self.recepcao).write({"ativo": False})
        self.assertIn("exclusao", self._eventos(legado))
        legado.with_user(self.recepcao).write({"ativo": True})
        self.assertTrue(legado.ativo)

    def test_aguardando_aprovacao_ativa_sem_os_nomes(self):
        """A aprovação do autoatendimento: o site já validou a linha, e o pedido de antes da 1910b
        (sem os nomes, já assinado) continua aprovável — pela aprovação, que corre em `sudo`
        (`gz_clinica_adesao`, `conferencia.py`). FF3 (F2-B1 da confirmação de segurança da f2): ligado
        por uma PESSOA, fora do `sudo`, o "aguardando" já não livra — a recepção marcava e ligava em
        duas gravações e o dependente entrava sem os nomes."""
        Vinculo = self.Vinculo.sudo().with_context(gz_termos_desligados=marca_do_servidor())
        pietra = Vinculo._gz_incluir_dependentes(self.v_titular, [{
            "nome": "Pietra Antes Souza", "data_nascimento": "2018-08-08"}],
            origem="autoatendimento", ativo=False)
        self.assertTrue(pietra.aguardando_aprovacao)
        with self.assertRaises(ValidationError) as erro:
            pietra.with_user(self.recepcao).with_context(gz_termos_desligados=True).write(
                {"ativo": True, "aguardando_aprovacao": False})
        self.assertRegex(str(erro.exception),
                         RECUSA % ("Pietra Antes Souza", "nome da mãe e nome do pai"))
        self.assertFalse(pietra.ativo)
        pietra.with_context(gz_termos_desligados=marca_do_servidor()).write(        # a aprovação: `sudo`
            {"ativo": True, "aguardando_aprovacao": False})
        self.assertTrue(pietra.ativo)
        self.assertFalse(pietra.paciente_id.gz_nome_mae)

    def test_transferencia_para_dependente_passa(self):
        """O titular antigo vira dependente na transferência (o vínculo já está ativo: nada "fica
        ativo"), sem os nomes."""
        velho = self._gz_paciente("Velho Titular Souza", vat="390.533.447-05")
        v_velho = self.Vinculo.create({"paciente_id": velho.id, "convenio_id": self.convenio.id,
                                       "numero_identificacao": "CART-FF2-V"})
        filha = self._gz_paciente("Filha Herdeira Souza", gz_nome_mae=MAE, gz_nome_pai=PAI)
        v_filha = self.Vinculo.create({
            "paciente_id": filha.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": velho.id,
            "numero_identificacao": "CART-FF2-V"})
        # O2B (D7): transferir é do gestor (aqui o administrador do sistema), com os documentos
        v_velho.gz_transferir_titularidade(
            v_filha, antigo_fica="dependente", motivo="Teste FF2",
            **docs_da_transferencia("separacao"))
        self.assertEqual(v_velho.tipo_titularidade, "dependente")
        self.assertTrue(v_velho.ativo)
        self.assertFalse(velho.gz_nome_mae)

    def test_sistema_em_sudo_nao_e_barrado(self):
        """DECISÃO A VALIDAR (notas da FF2): o código do sistema em `sudo` não passa por esta
        trava — quem chama valida antes (o site, `_gz_validar`). Ex.: o portal do `gz_clinica`
        sozinho, que inclui só com o nome (decisão 4 da f1)."""
        pelo_portal = self.Vinculo._gz_incluir_dependentes(self.v_titular, [{
            "nome": "Davi Portal Souza", "data_nascimento": "2019-09-09"}], origem="portal")
        self.assertTrue(pelo_portal.ativo)
        self.assertFalse(pelo_portal.paciente_id.gz_nome_pai)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff2")
class TestFiliacaoTexto(GzClinicaTestCase):
    """G1-B2 da auditoria de segurança da 1910b (`t_12`): a regra de texto (uma só, aqui) aceitava
    não-texto (`str()` de dicionário e lista), os invisíveis (os preenchedores do hangul são LETRA no
    `isalpha`; U+202E e os de largura zero são formatação) e o controle (NUL chegava ao banco: erro
    500). Na ficha e por RPC, o mesmo `write` do paciente."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # FL1 (20/10/2026): os dois nomes passaram a ser opcionais, salvo na unidade que liga "Nome
        # dos pais obrigatório"; este teste confere a 1910b, com a chave LIGADA em todas as empresas.
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": True})

    def _gravar(self, valor, campo="gz_nome_mae"):
        pessoa = self._gz_paciente("Texto Filiação FF2")
        pessoa.write({campo: valor})
        return pessoa[campo]

    def test_nao_texto_e_recusado(self):
        for valor in ({"a": "Maria Silva"}, ["Maria", "Silva"], True, 7):
            with self.subTest(valor=valor):
                with self.assertRaises(ValidationError) as erro:
                    self._gravar(valor)
                self.assertEqual(str(erro.exception), "Confira o nome da mãe.")

    def test_invisiveis_saem_e_so_preenchedor_fica_vazio(self):
        for valor, gravado in (
                ("\u3164\u3164\u3164", False), ("\uffa0\uffa0\uffa0", False),
                ("\u115f\u1160\u3164 \u2800", False),
                ("\u202eMaria Silva", "Maria Silva"), ("\u202e\u202e\u202eabc", "abc"),
                ("Maria\u200b Sil\u00adva\ufeff", "Maria Silva"),
                ("Maria\u3164\u3164Silva", "Maria Silva")):   # o preenchedor parece espaço
            with self.subTest(valor=valor):
                self.assertEqual(self._gravar(valor), gravado)
        # Só preenchedor = não informado: o dependente novo continua pedindo o nome.
        pessoa = self._gz_paciente("Invisível Filiação FF2", gz_nome_mae="\u3164\u3164\u3164",
                                   gz_nome_pai="José Carlos Souza")
        convenio = self.env["res.partner"].create({
            "name": "Convênio Texto (ff2)", "is_company": True, "is_convenio": True})
        titular = self._gz_paciente("Titular Texto FF2", vat="529.982.247-25")
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": convenio.id, "numero_identificacao": "T-FF2"})
        recepcao = new_test_user(self.env, login="ff2_recepcao_texto",
                                 groups="base.group_user,gz_clinica.group_recepcao")
        with self.assertRaises(ValidationError) as erro:
            self.env["gz.clinica.paciente.convenio"].with_user(recepcao).create({
                "paciente_id": pessoa.id, "convenio_id": convenio.id,
                "tipo_titularidade": "dependente", "titular_id": titular.id,
                "numero_identificacao": "T-FF2"})
        self.assertIn("falta: nome da mãe.", str(erro.exception))

    def test_controle_e_recusado_sem_erro_500(self):
        for valor in ("Maria\x00Silva", "Maria\x07Silva", "\x1b[31mMaria Silva"):
            with self.subTest(valor=repr(valor)):
                with self.assertRaises(ValidationError) as erro:
                    self._gravar(valor, "gz_nome_pai")
                self.assertEqual(str(erro.exception), "Confira o nome do pai.")
        # tab, quebra e os espaços Unicode continuam sendo espaço
        self.assertEqual(self._gravar("Maria\tda\nSilva\u3000Souza"), "Maria da Silva Souza")

    def test_nome_normal_com_acento_continua_passando(self):
        for valor, gravado in (
                ("  José da Conceição   Ávila-Müller ", "José da Conceição Ávila-Müller"),
                ("Maria D'Ávila Ñúñez", "Maria D'Ávila Ñúñez"), ("Não declarado", "Não declarado"),
                ("Zoë Brontë", "Zoë Brontë")):
            with self.subTest(valor=valor):
                self.assertEqual(self._gravar(valor), gravado)
