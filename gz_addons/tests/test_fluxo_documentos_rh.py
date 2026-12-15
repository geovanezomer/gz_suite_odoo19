# -*- coding: utf-8 -*-
"""O caminho entre "documentação pendente" e o documento anexado.

O alerta no topo da ficha lista o que falta. Estes testes verificam que
existe um caminho a partir dali — e que o caminho leva a um documento
que de fato CONTA como entregue.

O defeito que originou a suíte: o alerta cobrava e não oferecia como
resolver. O botão existia, mas no stat button do topo, longe do aviso.
A leitura natural virava "anexo pelo chatter?" ou "uso os 'Carregar
arquivos' que aparecem na aba Pessoal?" — e nenhuma das duas alimenta o
controle de validade.
"""
from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_rh")
class TestFluxoDocumentosRh(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Employee = cls.env["hr.employee"]
        cls.Anexo = cls.env["ir.attachment"]
        cls.clt = cls.env.ref("gz_addons.contract_type_clt")
        cls.emp = cls.Employee.create({
            "name": "Fluxo Docs",
            "gz_cpf": "529.982.247-25",
            "contract_type_id": cls.clt.id,
        })

    # ── O alerta oferece o caminho ─────────────────────────────────────

    def test_alerta_tem_botao_de_anexar(self):
        """Cobrança sem caminho no mesmo lugar ensina o operador a
        ignorar o aviso."""
        arch = etree.fromstring(
            self.Employee.get_view(view_type="form")["arch"])
        alertas = arch.xpath(
            "//div[contains(@class, 'alert')]"
            "[.//field[@name='gz_documentos_faltando']]")
        self.assertTrue(alertas, "o alerta de pendências sumiu")
        self.assertTrue(
            alertas[0].xpath(".//button[@name='action_gz_documentos_rh']"),
            "o alerta cobra os documentos mas não oferece como anexar")

    def _tipo_identificacao(self):
        """O tipo "documento de identificação", garantidamente ativo.

        Os testes referenciavam gz_addons.tipo_doc_rh_identificacao
        direto. Isso quebrou na primeira base com uso real: alguém
        DESATIVOU o tipo no gzcon — operação legítima, se a clínica
        decidiu não exigir mais RG/CNH.

        O teste verifica o MECANISMO de pendência, não a política de
        quais documentos a clínica exige. Reativar no escopo do teste
        mantém as duas coisas separadas: a base decide o que exigir, o
        teste verifica se a exigência funciona.

        active volta ao original no rollback do teste.
        """
        # env.ref e NÃO self._tipo_identificacao(): a substituição em
        # massa que criou este helper trocou também a chamada aqui
        # dentro, e ele passou a invocar a si mesmo —
        # RecursionError em seis testes que antes passavam.
        tipo = self.env.ref("gz_addons.tipo_doc_rh_identificacao")
        # active E obrigatorio: a pendência só aparece se as duas
        # estiverem ligadas. No gzcon o tipo estava desativado, e
        # reativar sozinho não bastava — `obrigatorio` não tem default
        # no modelo, então pode estar falso em base com uso real.
        #
        # Garantir os dois no escopo do teste mantém a separação: a base
        # decide o que exigir, o teste verifica se a exigência funciona.
        tipo.write({"active": True, "obrigatorio": True,
                    "aplica_a_funcionario": True})
        return tipo

    def test_bloco_admissional_no_formulario(self):
        """Além do alerta, um ponto fixo na aba Pessoal — onde o
        operador procura depois que o alerta some."""
        arch = etree.fromstring(
            self.Employee.get_view(view_type="form")["arch"])
        self.assertTrue(
            arch.xpath("//group[@name='gz_docs_admissional']"),
            "não há acesso aos documentos fora do alerta")

    def test_anexos_nativos_ocultos(self):
        """Um só lugar para anexar documento de identificação.

        id_card e driving_license são Binary do hr, sem tipo e sem
        validade. Tentamos primeiro apenas renomear o grupo para
        explicar a diferença; não resolve — dois lugares para anexar a
        cópia do RG é convite a anexar no errado, e quem anexa no nativo
        acha que cumpriu a exigência enquanto o alerta segue cobrando.

        Ocultos, não removidos: os campos continuam no banco e quem já
        anexou não perde o arquivo.
        """
        arch = etree.fromstring(
            self.Employee.get_view(view_type="form")["arch"])
        grupos = arch.xpath("//group[@name='hr_document_group']")
        self.assertTrue(grupos, "a âncora nativa sumiu do formulário")
        self.assertEqual(
            grupos[0].get("invisible"), "1",
            "o grupo de anexos nativos voltou a aparecer")
        # e os campos seguem existindo no modelo
        self.assertIn("id_card", self.Employee._fields)

    # ── O caminho leva a documento que conta ──────────────────────────

    def test_acao_preseleciona_o_tipo_pendente(self):
        """Quem chega pelo alerta não deveria ter de descobrir qual tipo
        escolher — e tipo em branco é justamente o que faz o documento
        não contar como entregue."""
        acao = self.emp.action_gz_documentos_rh()
        ctx = acao["context"]
        self.assertEqual(ctx["default_res_model"], "hr.employee")
        self.assertEqual(ctx["default_res_id"], self.emp.id)
        self.assertTrue(ctx["default_gz_documento_rh"])
        self.assertIn(
            "default_gz_tipo_documento_id", ctx,
            "a ação não sugere o tipo que está faltando")
        tipo = self.env["gz.tipo.documento"].browse(
            ctx["default_gz_tipo_documento_id"])
        self.assertIn(tipo, self.emp._gz_tipos_exigidos())

    def test_anexo_pelo_fluxo_sai_das_pendencias(self):
        tipo = self._tipo_identificacao()
        self.assertIn(tipo.name, self.emp.gz_documentos_faltando or "")
        self.Anexo.create({
            "name": "rg.pdf", "type": "binary", "datas": b"dGVzdGU=",
            "res_model": "hr.employee", "res_id": self.emp.id,
            "gz_tipo_documento_id": tipo.id,
        })
        self.emp.invalidate_recordset()
        self.assertNotIn(tipo.name, self.emp.gz_documentos_faltando or "")

    def test_anexo_sem_tipo_nao_conta(self):
        """O caso do chatter: arquivo solto não é entrega.

        Sem tipo não há validade nem aviso de vencimento — e é o tipo
        que diz se aquele arquivo é o exame que vence em 365 dias ou o
        comprovante que vence em 90. Aceitar sem tipo seria aceitar um
        arquivo que ninguém sabe o que é.
        """
        antes = self.emp.gz_documentos_faltando
        anexo = self.Anexo.create({
            "name": "foto_do_rg.jpg", "type": "binary", "datas": b"dGVzdGU=",
            "res_model": "hr.employee", "res_id": self.emp.id,
        })
        self.emp.invalidate_recordset()
        self.assertFalse(
            anexo.gz_documento_rh,
            "anexo sem tipo não pode ser marcado como documento de RH")
        self.assertEqual(
            antes, self.emp.gz_documentos_faltando,
            "anexo sem tipo não pode reduzir as pendências")

    def test_acao_explica_o_chatter_na_tela_vazia(self):
        """O operador que chega e não vê nada precisa entender por quê —
        inclusive se já tinha arrastado algo no chatter."""
        acao = self.emp.action_gz_documentos_rh()
        self.assertIn("chatter", (acao.get("help") or "").lower())
