# -*- coding: utf-8 -*-
"""A UC como registro, e a conferência contra a remessa.

**O problema**, apontado com o relatório real da CERGAPA (07/2026): a
UC era `Char` livre. Os 213 números têm de 9 a 12 caracteres, com
pontos e hífen — `996.091-30`, `3.249.091-84`. Digitar isso erra, e o
erro só aparece na conciliação do mês seguinte, quando a UC não casa e
o associado some da remessa.

**A conferência é a informação mais útil da remessa.** Os valores são
múltiplos da mensalidade: R$ 72 com mensalidade de R$ 36 são duas
pessoas. Comparar com o cadastro revela dependente faltando ANTES de
ele chegar à recepção e não estar no sistema.
"""
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import ValidationError


@tagged("post_install", "-at_install", "gz_uc")
class TestUC(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.UC = cls.env["gz.clinica.uc"]
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.coop = cls.env["res.partner"].create({
            "name": "Cergapa (teste)", "is_company": True,
            "is_convenio": True, "is_cooperativa": True,
            "valor_mensalidade": 36.0, "valor_dependente": 36.0,
        })
        cls.outra = cls.env["res.partner"].create({
            "name": "Aliança (teste)", "is_company": True,
            "is_convenio": True, "is_cooperativa": True,
            "valor_mensalidade": 36.0,
        })
        cls.titular = cls.env["res.partner"].create(
            {"name": "Titular UC2 (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        cls.dependente = cls.env["res.partner"].create(
            {"name": "Dep UC2 (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})

    def _uc(self, numero="3.249.091-84", valor=36.0):
        return self.UC.create({
            "numero": numero, "cooperativa_id": self.coop.id,
            "consumidor": "ADAO NUNCIO FELICIANO", "valor_remessa": valor,
            "competencia_remessa": "07/2026",
        })

    # ══════════════════════════════════════════════════════════════════
    # Dígitos — a chave do casamento
    # ══════════════════════════════════════════════════════════════════
    def test_digitos_ignoram_a_formatacao(self):
        """`996.091-30` e `0996.091-30` são a MESMA UC.

        Como texto seriam duas, e a cooperativa muda a formatação entre
        um mês e outro.
        """
        uc = self._uc("996.091-30")
        self.assertEqual(uc.numero_digitos, "99609130")

    def test_localizar_casa_por_digitos(self):
        uc = self._uc("3.249.091-84")
        achada = self.UC.gz_localizar("324909184", self.coop)
        self.assertEqual(achada, uc)
        achada2 = self.UC.gz_localizar("3.249.091-84", self.coop)
        self.assertEqual(achada2, uc)

    def test_nao_duplica_com_formato_diferente(self):
        """A regressão que importa no ciclo mensal.

        Sem casar por dígitos, cada mudança de formatação criaria uma UC
        nova, e a conferência diria que ninguém está cadastrado.
        """
        self._uc("3.249.091-84")
        antes = self.UC.search_count([("cooperativa_id", "=", self.coop.id)])
        self.UC.gz_localizar("3249091-84", self.coop, criar=True)
        self.assertEqual(
            self.UC.search_count([("cooperativa_id", "=", self.coop.id)]),
            antes, "Criou UC duplicada por causa da formatação.")

    def test_mesma_uc_em_cooperativas_diferentes_e_permitida(self):
        """Duas cooperativas podem numerar UCs igual — são universos
        separados, e a constraint é por cooperativa."""
        self._uc()
        outra = self.UC.create({
            "numero": "3.249.091-84", "cooperativa_id": self.outra.id})
        self.assertTrue(outra.exists())

    def test_uc_sem_digito_e_recusada(self):
        with self.assertRaises(ValidationError):
            self.UC.create({"numero": "sem numero",
                            "cooperativa_id": self.coop.id})

    # ══════════════════════════════════════════════════════════════════
    # Conferência contra a remessa
    # ══════════════════════════════════════════════════════════════════
    def _vincular(self, paciente, uc, tipo="titular", titular=None):
        return self.Vinculo.create({
            "paciente_id": paciente.id,
            "numero_identificacao": "TST0006", "convenio_id": self.coop.id,
            "uc_id": uc.id,
            "tipo_titularidade": tipo,
            "titular_id": titular.id if titular else False,
            "ativo": True,
        })

    def test_valor_revela_quantas_pessoas(self):
        """R$ 72 com mensalidade de R$ 36 são duas pessoas.

        É a leitura que o relatório real permite: 181 UCs a R$ 36,
        22 a R$ 72, 4 a R$ 108.
        """
        uc = self._uc(valor=108.0)
        self.assertEqual(uc.pessoas_esperadas, 3)

    def test_faltando_dependente_e_sinalizado(self):
        """O caso que a recepção descobre hoje quando o dependente
        chega e não está no sistema."""
        uc = self._uc(valor=72.0)
        self._vincular(self.titular, uc)
        uc.invalidate_recordset()
        self.assertEqual(uc.conferencia, "faltam")
        self.assertEqual(uc.pessoas_esperadas, 2)
        self.assertEqual(uc.pessoas_cadastradas, 1)

    def test_confere_quando_bate(self):
        uc = self._uc(valor=72.0)
        self._vincular(self.titular, uc)
        self._vincular(self.dependente, uc, "dependente", self.titular)
        uc.invalidate_recordset()
        self.assertEqual(uc.conferencia, "ok")

    def test_cadastrado_a_mais_e_sinalizado(self):
        """Alguém saiu sem baixa, ou a remessa veio incompleta."""
        uc = self._uc(valor=36.0)
        self._vincular(self.titular, uc)
        self._vincular(self.dependente, uc, "dependente", self.titular)
        uc.invalidate_recordset()
        self.assertEqual(uc.conferencia, "sobram")

    def test_vinculo_inativo_sai_da_conferencia(self):
        uc = self._uc(valor=36.0)
        self._vincular(self.titular, uc)
        dep = self._vincular(self.dependente, uc, "dependente", self.titular)
        dep.ativo = False
        uc.invalidate_recordset()
        self.assertEqual(uc.conferencia, "ok")

    def test_sem_remessa_nao_finge_conferir(self):
        """UC criada à mão, sem valor, não pode dizer "confere" —
        seria afirmar o que não se sabe."""
        uc = self.UC.create({"numero": "1.111.111-11",
                             "cooperativa_id": self.coop.id})
        self.assertEqual(uc.conferencia, "sem_remessa")

    def test_arredondamento_nao_perde_pessoa(self):
        """R$ 108 ÷ 36 pode dar 2.9999 em ponto flutuante.

        Truncar diria que a cooperativa cobra dois quando cobra três — e
        a UC apareceria como "sobram" sem motivo.
        """
        uc = self._uc(valor=108.0)
        self.assertEqual(uc.pessoas_esperadas, 3)
        uc.valor_remessa = 144.0
        uc.invalidate_recordset()
        self.assertEqual(uc.pessoas_esperadas, 4)

    # ══════════════════════════════════════════════════════════════════
    def test_uc_de_outra_cooperativa_e_recusada(self):
        """Ligar associado da Cergapa a uma UC da Aliança faria a
        remessa de nenhuma das duas fechar."""
        alheia = self.UC.create({
            "numero": "9.999.999-99", "cooperativa_id": self.outra.id})
        with self.assertRaises(ValidationError):
            self.Vinculo.create({
                "paciente_id": self.titular.id,
                "numero_identificacao": "TST0007", "convenio_id": self.coop.id,
                "uc_id": alheia.id,
                "tipo_titularidade": "titular",
            })

    def test_escolher_uc_preenche_o_numero(self):
        """O que substitui a digitação.

        Resolve também o cadastro do dependente ANTES do titular: a UC
        existe desde a importação e não depende de haver vínculo de
        titular para copiar dela.
        """
        uc = self._uc()
        vinculo = self.Vinculo.new({
            "paciente_id": self.titular.id,
            "numero_identificacao": "TST0008", "convenio_id": self.coop.id,
            "uc_id": uc.id,
        })
        vinculo._onchange_uc_id()
        self.assertEqual(vinculo.numero_identificacao, uc.numero)


@tagged("post_install", "-at_install", "gz_uc_titular")
class TestAlertaTitular(TransactionCase):
    """O nome do cadastro bate com o consumidor da UC?

    **Não bloqueia, avisa.** A UC pode legitimamente estar no nome do
    cônjuge, do pai, de quem assinou a conta de luz — bloquear travaria
    cadastro correto e mandaria a recepção resolver por fora.

    Mas divergência costuma significar UC trocada, e descobrir isso só
    na conciliação do mês seguinte é caro: o associado some da remessa e
    ninguém sabe por quê.

    **Só para titular.** Dependente com nome diferente do consumidor é o
    caso NORMAL — acusar aí treinaria o operador a ignorar o aviso, que
    é o pior desfecho de uma verificação.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.UC = cls.env["gz.clinica.uc"]
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.coop = cls.env["res.partner"].create({
            "name": "Coop Titular (teste)", "is_company": True,
            "is_convenio": True, "is_cooperativa": True,
            "valor_mensalidade": 36.0,
        })

    def _uc(self, consumidor):
        return self.UC.create({
            "numero": "3.249.091-84", "cooperativa_id": self.coop.id,
            "consumidor": consumidor,
        })

    def _paciente(self, nome):
        return self.env["res.partner"].create(
            {"name": nome, "is_paciente": True, "data_nascimento": "1985-01-01"})

    def _vinculo(self, nome, consumidor, tipo="titular"):
        uc = self._uc(consumidor)
        paciente = self._paciente(nome)
        titular = False
        if tipo == "dependente":
            # O titular precisa de vínculo ATIVO no mesmo convênio
            # (_check_familia_integra, 26/09/2026).
            titular = self._paciente("Outro Titular (teste)")
            self.Vinculo.create({
                "paciente_id": titular.id, "numero_identificacao": "TST0009",
                "convenio_id": self.coop.id, "uc_id": uc.id})
        return self.Vinculo.create({
            "paciente_id": paciente.id,
            "numero_identificacao": "TST0009", "convenio_id": self.coop.id,
            "uc_id": uc.id,
            "tipo_titularidade": tipo,
            "titular_id": titular.id if titular else False,
        })

    # ══════════════════════════════════════════════════════════════════
    def test_acento_e_maiuscula_nao_geram_alerta(self):
        """A cooperativa manda "ADAO"; o cadastro tem "Adão"."""
        v = self._vinculo("Adão Nuncio Feliciano", "ADAO NUNCIO FELICIANO")
        self.assertFalse(v.gz_alerta_titular)

    def test_nome_parcial_nao_gera_alerta(self):
        """"Adao Feliciano" e "ADAO NUNCIO FELICIANO" são a mesma pessoa.

        Exigir igualdade completa acusaria toda abreviação, e o operador
        aprenderia a ignorar.
        """
        self.assertFalse(
            self._vinculo("Adao Feliciano",
                          "ADAO NUNCIO FELICIANO").gz_alerta_titular)

    def test_abreviacao_nao_gera_alerta(self):
        self.assertFalse(
            self._vinculo("ADAO N FELICIANO",
                          "ADAO NUNCIO FELICIANO").gz_alerta_titular)

    def test_conectivo_nao_conta(self):
        """"João da Silva" e "JOAO SILVA" são a mesma pessoa."""
        self.assertFalse(
            self._vinculo("João da Silva", "JOAO SILVA").gz_alerta_titular)

    # ══════════════════════════════════════════════════════════════════
    def test_conjuge_gera_alerta(self):
        """Só o sobrenome em comum — o caso que mais importa pegar."""
        v = self._vinculo("Maria Luiza Zomer", "GEOVANE ZOMER")
        self.assertTrue(v.gz_alerta_titular)
        self.assertIn("GEOVANE ZOMER", v.gz_alerta_titular)

    def test_pessoa_totalmente_diferente_gera_alerta(self):
        """UC trocada — nenhum nome em comum."""
        self.assertTrue(
            self._vinculo("Pedro Alves", "ANDRE KONS").gz_alerta_titular)

    # ══════════════════════════════════════════════════════════════════
    def test_dependente_nunca_gera_alerta(self):
        """Nome diferente do consumidor é o caso NORMAL do dependente.

        Acusar aqui treinaria o operador a ignorar o aviso — e aí ele
        não veria a UC trocada do titular.
        """
        v = self._vinculo("Pedro Alves", "ANDRE KONS", tipo="dependente")
        self.assertFalse(v.gz_alerta_titular)

    def test_uc_sem_consumidor_nao_gera_alerta(self):
        """Sem dado para comparar, não se acusa nada.

        UC criada à mão, antes da primeira remessa, não tem consumidor.
        """
        self.assertFalse(
            self._vinculo("Qualquer Nome", False).gz_alerta_titular)

    def test_alerta_nao_bloqueia_o_salvamento(self):
        """A metade que faz o desenho funcionar.

        A UC no nome do cônjuge é cadastro CORRETO; travá-lo mandaria a
        recepção resolver por fora do sistema.
        """
        v = self._vinculo("Maria Luiza Zomer", "GEOVANE ZOMER")
        self.assertTrue(v.exists())
        self.assertTrue(v.gz_alerta_titular)

    def test_alerta_some_ao_corrigir(self):
        v = self._vinculo("Pedro Alves", "ANDRE KONS")
        self.assertTrue(v.gz_alerta_titular)
        v.uc_id.consumidor = "PEDRO ALVES SOUZA"
        v.invalidate_recordset(["gz_alerta_titular"])
        self.assertFalse(v.gz_alerta_titular)

    def test_dependente_nao_tem_o_alerta(self):
        """O alerta é do TITULAR (dono da UC). 26/09/2026: antes o teste
        convertia um titular em dependente por edição — a titularidade
        não muda mais por edição; o dependente já nasce dependente."""
        v = self._vinculo("Pedro Alves", "ANDRE KONS", tipo="dependente")
        self.assertFalse(v.gz_alerta_titular)


@tagged("post_install", "-at_install", "gz_uc_competencia")
class TestUcUnificada(TransactionCase):
    """A UC absorveu a remessa — decisão de 30/08/2026.

    Havia dois menus para a mesma coisa. A linha da remessa guardava os
    MESMOS dados com outros nomes (`uc`/`numero`, `nome`/`consumidor`,
    `valor`/`valor_remessa`), e o envelope por competência atrapalhava:
    a mesma UC aparecia em N remessas e ninguém sabia qual era a atual.

    > "No fim o objetivo é ter a UC e o nome do titular. E com as UCs,
    > cooperados aumentando ou diminuindo, pode-se extrair dados para
    > relatórios de ativos, inativos."

    A UC é o registro principal; a competência é o histórico dela.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.UC = cls.env["gz.clinica.uc"]
        cls.Comp = cls.env["gz.clinica.uc.competencia"]
        cls.coop = cls.env["res.partner"].create({
            "name": "Coop Unificada (teste)", "is_company": True,
            "is_convenio": True, "is_cooperativa": True,
            "valor_mensalidade": 36.0,
        })

    def _uc(self, numero="3.111.091-10", **extra):
        vals = {"numero": numero, "cooperativa_id": self.coop.id}
        vals.update(extra)
        return self.UC.create(vals)

    # ══════════════════════════════════════════════════════════════════
    def test_importar_com_competencia_grava_historico(self):
        """A regressão da unificação.

        Sem isto, a planilha preencheria a UC e a série ficaria vazia —
        e é a série que responde "quantos entraram e saíram".
        """
        uc = self._uc(competencia_remessa="07/2026", valor_remessa=72.0)
        self.assertEqual(len(uc.competencia_ids), 1)
        self.assertEqual(uc.competencia_ids[0].valor, 72.0)

    def test_reimportar_a_mesma_competencia_nao_duplica(self):
        """Planilha reenviada corrige, não duplica.

        É o oposto do que a remessa fazia — criava um envelope novo a
        cada importação.
        """
        uc = self._uc(competencia_remessa="07/2026", valor_remessa=72.0)
        uc.write({"competencia_remessa": "07/2026", "valor_remessa": 108.0})
        self.assertEqual(len(uc.competencia_ids), 1)
        self.assertEqual(uc.competencia_ids[0].valor, 108.0)

    def test_competencia_nova_acrescenta_a_serie(self):
        uc = self._uc(competencia_remessa="07/2026", valor_remessa=72.0)
        uc.write({"competencia_remessa": "08/2026", "valor_remessa": 108.0})
        self.assertEqual(len(uc.competencia_ids), 2)

    def test_a_uc_espelha_a_competencia_MAIS_RECENTE(self):
        """Reimportar mês antigo não sobrescreve o atual."""
        uc = self._uc(competencia_remessa="08/2026", valor_remessa=108.0)
        self.Comp.gz_registrar(uc, "07/2026", valor=36.0)
        uc.invalidate_recordset()
        self.assertEqual(uc.competencia_remessa, "08/2026")
        self.assertEqual(uc.valor_remessa, 108.0)

    def test_nao_entra_em_recursao(self):
        """`gz_registrar` escreve de volta na UC para espelhar.

        Sem a guarda de contexto, aquele write dispararia este de
        novo, em ciclo — e o teste travaria em vez de falhar.
        """
        uc = self._uc(competencia_remessa="07/2026", valor_remessa=72.0)
        uc.write({"competencia_remessa": "09/2026", "valor_remessa": 144.0})
        self.assertEqual(len(uc.competencia_ids), 2)

    # ══════════════════════════════════════════════════════════════════
    # O objetivo: ativos, inativos, variação
    # ══════════════════════════════════════════════════════════════════
    def test_situacao_permite_contar_ativos(self):
        self._uc("1.111.111-11", situacao="ativo")
        self._uc("2.222.222-22", situacao="cancelado")
        ativos = self.UC.search_count([
            ("cooperativa_id", "=", self.coop.id),
            ("situacao", "=", "ativo")])
        self.assertEqual(ativos, 1)

    def test_serie_permite_comparar_meses(self):
        """"Cooperados aumentando ou diminuindo" — a pergunta que a
        unificação existe para responder."""
        uc1 = self._uc("3.333.333-33")
        uc2 = self._uc("4.444.444-44")
        self.Comp.gz_registrar(uc1, "07/2026", valor=36.0, situacao="ativo")
        self.Comp.gz_registrar(uc2, "07/2026", valor=36.0, situacao="ativo")
        self.Comp.gz_registrar(uc1, "08/2026", valor=36.0, situacao="ativo")
        self.Comp.gz_registrar(uc2, "08/2026", valor=0.0,
                               situacao="cancelado")

        julho = self.Comp.search_count([
            ("cooperativa_id", "=", self.coop.id),
            ("competencia", "=", "07/2026"), ("situacao", "=", "ativo")])
        agosto = self.Comp.search_count([
            ("cooperativa_id", "=", self.coop.id),
            ("competencia", "=", "08/2026"), ("situacao", "=", "ativo")])
        self.assertEqual(julho, 2)
        self.assertEqual(agosto, 1)

    def test_mesma_competencia_duas_vezes_e_recusada(self):
        uc = self._uc("5.555.555-55")
        self.Comp.create({"uc_id": uc.id, "competencia": "07/2026"})
        with self.assertRaises(Exception):
            self.Comp.create({"uc_id": uc.id, "competencia": "07/2026"})

    def test_modelo_de_importacao_e_gerado(self):
        acao = self.UC.action_gz_baixar_modelo()
        self.assertEqual(acao["type"], "ir.actions.act_url")
        self.assertIn("download=true", acao["url"])
