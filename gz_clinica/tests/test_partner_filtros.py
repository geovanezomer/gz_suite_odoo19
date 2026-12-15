# -*- coding: utf-8 -*-
"""Painel de filtros nos contatos.

A ideia veio do `muk_contacts`, mas `<searchpanel>` é **nativo do
Odoo** — o MUK só o configura.

**`gz_papel_ids` é `Many2many`, não `Selection`.** A primeira versão
usava cascata: convênio, depois funcionário, depois representante,
depois paciente.

Um contato tem VÁRIOS papéis ao mesmo tempo, e o caso que revelou isso
foi real: um paciente que também é funcionário da clínica. A cascata o
classificava como funcionário, e ele **sumia do filtro "Pacientes"** —
que é o mais usado.

Cascata força escolha onde não há escolha a fazer.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_partner_filtros")
class TestPartnerFiltros(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Partner = cls.env["res.partner"]

    def _codigos(self, parceiro):
        return set(parceiro.gz_papel_ids.mapped("codigo"))

    # ══════════════════════════════════════════════════════════════════
    # Papéis
    # ══════════════════════════════════════════════════════════════════
    def test_papeis_de_fabrica_instalados(self):
        """Sem eles o compute não acha o código e o painel fica vazio."""
        Papel = self.env["gz.clinica.papel"]
        # 26/09/2026: Pacientes, Comissionados, CLT, PJ e Fornecedores.
        self.assertEqual(Papel.search_count([]), 5)

    def test_paciente_recebe_o_papel(self):
        p = self.Partner.create(
            {"name": "Pac Filtro (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        self.assertIn("paciente", self._codigos(p))

    def test_paciente_QUE_TAMBEM_e_funcionario_tem_os_DOIS(self):
        """**A regressão que motivou a troca.**

        O Geovane tem "É Paciente" ligado e é funcionário. A cascata o
        classificava só como funcionário, e o filtro "Pacientes"
        voltava vazio.
        """
        p = self.Partner.create(
            {"name": "Dupla Filtro (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        self.env["hr.employee"].create(
            {"name": "Dupla Filtro (teste)", "work_contact_id": p.id})
        p.invalidate_recordset(["gz_papel_ids"])
        # 26/09/2026: "funcionário" virou "clt" (e "pj" pelo tipo de contrato).
        self.assertEqual(self._codigos(p), {"paciente", "clt"})

    def test_convenio_NAO_recebe_papel(self):
        """Convênio tem seção PRÓPRIA no painel.

        Tê-lo também nos papéis significava clicar em dois lugares para
        a mesma pergunta.
        """
        c = self.Partner.create({
            "name": "Coop Filtro (teste)", "is_company": True,
            "is_convenio": True})
        self.assertFalse(c.gz_papel_ids)

    def test_contato_sem_papel_clinico_fica_vazio(self):
        self.assertFalse(
            self.Partner.create({"name": "Fornecedor (teste)"}).gz_papel_ids)

    def test_papel_e_armazenado(self):
        """O `searchpanel` agrupa, e compute não armazenado não
        agrupa."""
        self.assertTrue(self.Partner._fields["gz_papel_ids"].store)

    def test_comissionado_ao_CRIAR(self):
        """**A regressão da Maria Silva.**

        `agent` não está no `@api.depends` — `commission_oca` não é
        dependência declarada, e citá-lo abortaria a instalação.

        Sem o `create` sobrescrito, contato criado já marcado nascia
        sem papel, e o filtro voltava vazio.
        """
        if "agent" not in self.Partner._fields:
            self.skipTest("commission_oca não instalado")
        r = self.Partner.create(
            {"name": "Com Filtro (teste)", "agent": True})
        self.assertIn("comissionado", self._codigos(r))

    def test_comissionado_ao_MARCAR_depois(self):
        if "agent" not in self.Partner._fields:
            self.skipTest("commission_oca não instalado")
        r = self.Partner.create({"name": "Com Depois (teste)"})
        self.assertFalse(self._codigos(r))
        r.agent = True
        self.assertIn("comissionado", self._codigos(r))

    def test_paciente_E_comissionado_acumulam(self):
        """"Não há problemas em cumular, só não podemos esconder."""
        if "agent" not in self.Partner._fields:
            self.skipTest("commission_oca não instalado")
        r = self.Partner.create({
            "name": "Ambos (teste)", "is_paciente": True, "data_nascimento": "1985-01-01", "agent": True})
        self.assertEqual(self._codigos(r), {"paciente", "comissionado"})

    def test_tipo_de_contrato_vem_do_funcionario(self):
        """Filtro RAIS: PJ, CLT e os demais tipos do Odoo."""
        p = self.Partner.create({"name": "Contrato (teste)"})
        tipo = self.env["hr.contract.type"].search([], limit=1)
        emp = self.env["hr.employee"].create({
            "name": "Contrato (teste)", "work_contact_id": p.id,
            "contract_type_id": tipo.id if tipo else False})
        p.invalidate_recordset(["gz_contrato_id"])
        if tipo:
            self.assertEqual(p.gz_contrato_id, tipo)
        self.assertTrue(emp.exists())

    def test_sem_funcionario_nao_tem_contrato(self):
        self.assertFalse(
            self.Partner.create({"name": "Sem emp (teste)"}).gz_contrato_id)

    # ══════════════════════════════════════════════════════════════════
    # Convênio
    # ══════════════════════════════════════════════════════════════════
    def test_convenio_do_vinculo_ATIVO(self):
        """Vínculo inativo não conta: o filtro responde "quem é
        associado hoje"."""
        coop = self.Partner.create({
            "name": "Coop Vinc (teste)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0})
        pac = self.Partner.create(
            {"name": "Pac Vinc (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": pac.id, "convenio_id": coop.id,
            "numero_identificacao": "FILT1", "ativo": True})
        pac.invalidate_recordset(["gz_convenio_id"])
        self.assertEqual(pac.gz_convenio_id, coop)

        vinculo.ativo = False
        pac.invalidate_recordset(["gz_convenio_id"])
        self.assertFalse(pac.gz_convenio_id)

    def test_painel_do_convenio_lista_so_convenios(self):
        """O `searchpanel` IGNORA o domain da definição do campo.

        Sem o domain na view, listava todos os contatos em vez dos
        cinco convênios.
        """
        painel = self._painel()
        campo = self._campo(painel, "gz_convenio_id")
        self.assertIn("is_convenio", campo)

    # ══════════════════════════════════════════════════════════════════
    # Cidade
    # ══════════════════════════════════════════════════════════════════
    def test_cidade_vira_relacao(self):
        """`city` é Char e o `searchpanel` não agrupa por texto."""
        p = self.Partner.create(
            {"name": "Contato Cidade (teste)", "city": "Içara"})
        self.assertTrue(p.gz_cidade_id)

    def test_cidade_nao_duplica_por_estado(self):
        """A duplicata vista em 30/08: "ICARA" e "Icara".

        O `gz_localizar` filtrava por `state_id`, e contato com estado
        preenchido gerava registro separado do sem estado.
        """
        sc = self.env["res.country.state"].search(
            [("code", "=", "SC")], limit=1)
        a = self.Partner.create(
            {"name": "Com estado (teste)", "city": "Içara",
             "state_id": sc.id if sc else False})
        b = self.Partner.create(
            {"name": "Sem estado (teste)", "city": "ICARA"})
        self.assertEqual(a.gz_cidade_id, b.gz_cidade_id)

    def test_cidade_grava_com_grafia_consistente(self):
        """`title()` preserva o acento como veio.

        "MORRO DA FUMAÇA" vira "Morro Da Fumaça" — o Ç não some. A
        normalização SEM acento existe só na `chave`, que é o que casa
        as grafias; o `name` guarda o que o usuário digitou, com
        caixa arrumada.
        """
        p = self.Partner.create(
            {"name": "Grafia (teste)", "city": "MORRO DA FUMAÇA"})
        self.assertEqual(p.gz_cidade_id.name, "Morro Da Fumaça")

    # ══════════════════════════════════════════════════════════════════
    # A view
    # ══════════════════════════════════════════════════════════════════
    def _painel(self):
        from pathlib import Path
        from odoo.tools import file_path
        arq = Path(file_path("gz_clinica")) / "views" / \
            "partner_filtros_views.xml"
        # **Corta pelos índices, não por regex de grupo.**
        #
        # `re.search` com `(.*?)` casava a partir da primeira MENÇÃO a
        # `<searchpanel>` — que está num comentário XML acima do bloco
        # real. O teste lia o comentário e acusava `expand="0"` e
        # campos `char` que não existem no painel.
        # **Remove os comentários ANTES de procurar.**
        #
        # `<searchpanel>` aparece três vezes no arquivo, e duas são
        # menções dentro de `<!-- -->`. Tanto o regex quanto o
        # `.index()` paravam na primeira — o teste lia o comentário e
        # acusava `expand="0"` e campos `char` que não existem no
        # painel.
        import re as _re
        texto = _re.sub(r"<!--.*?-->", "",
                        arq.read_text(encoding="utf-8"), flags=_re.S)
        i = texto.index("<searchpanel>") + len("<searchpanel>")
        return texto[i:texto.index("</searchpanel>")]

    def _campo(self, painel, nome):
        import re
        return re.search(
            r'<field name="%s"[^>]*>' % nome, painel, re.S).group(0)

    def test_searchpanel_nao_cita_boolean(self):
        """Boolean quebra em silêncio: o painel não aparece."""
        import re
        for campo in re.findall(r'<field name="([a-z_]+)"',
                                self._painel()):
            tipo = self.Partner._fields[campo].type
            self.assertIn(
                tipo, ("many2one", "many2many", "selection"),
                "%s é %s — o searchpanel não o renderiza." % (campo, tipo))

    def test_secoes_nascem_expandidas(self):
        """Recolhida, a seção parece não existir. Exceção DE PROPÓSITO
        (26/09/2026): a cidade mostra só as cidades presentes na lista —
        expandida, listava todas as cidades cadastradas, a maioria vazia."""
        import re
        painel = self._painel()
        for campo in ("gz_papel_ids", "gz_convenio_id", "company_id"):
            trecho = re.search(r'<field name="%s"[^>]*>' % campo, painel)
            self.assertIn('expand="1"', trecho.group(0), campo)
        cidade = re.search(r'<field name="gz_cidade_id"[^>]*>', painel)
        self.assertIn('expand="0"', cidade.group(0))

    def test_as_cinco_secoes_existem(self):
        import re
        campos = re.findall(r'<field name="([a-z_]+)"', self._painel())
        # 26/09/2026: "Tipo de contrato" saiu — CLT e PJ viraram papéis.
        for esperado in ("gz_papel_ids", "gz_convenio_id",
                         "gz_cidade_id", "company_id"):
            self.assertIn(esperado, campos)
        self.assertNotIn("gz_contrato_id", campos)

    # ══════════════════════════════════════════════════════════════════
    # Achados da auditoria de 30/08/2026
    # ══════════════════════════════════════════════════════════════════
    def test_cidade_tem_chave_indexada(self):
        """**A correção do N+1 quadrático.**

        `gz_localizar` fazia `search([])` e normalizava o nome de CADA
        cidade, a cada chamada — e o compute o chamava por contato. Com
        500 contatos e 20 cidades, eram 10.000 normalizações.

        Se alguém remover o índice, o casamento volta a varrer.
        """
        Cidade = self.env["gz.clinica.cidade"]
        self.assertTrue(Cidade._fields["chave"].store)
        self.assertTrue(Cidade._fields["chave"].index)

    def test_lote_com_a_mesma_cidade_cria_UM_registro(self):
        """Dez contatos da mesma cidade nova criavam dez registros.

        O compute agrupa por chave e reusa o que acabou de criar.
        """
        antes = self.env["gz.clinica.cidade"].search_count([])
        contatos = self.Partner.create([
            # Cidade que NENHUM outro teste usa: "Nova Veneza" já era
            # criada noutro caso, e o contador dava zero.
            {"name": "Lote %s (teste)" % n, "city": "Vila Lote Teste"}
            for n in range(5)
        ])
        # **Compute armazenado é PREGUIÇOSO.** Ele só roda quando o
        # campo é lido — `create` sozinho não dispara.
        #
        # Não é defeito: é como o Odoo evita calcular o que ninguém
        # pediu. Mas o teste precisa ler para medir.
        contatos.mapped("gz_cidade_id")
        depois = self.env["gz.clinica.cidade"].search_count([])
        self.assertEqual(depois - antes, 1)
        # E todos apontam para a MESMA cidade.
        self.assertEqual(len(contatos.mapped("gz_cidade_id")), 1)

    def test_chave_normaliza_acento_e_caixa(self):
        from odoo.addons.gz_clinica.models.partner_filtros import (
            chave_do_nome)
        self.assertEqual(chave_do_nome("Içara"), chave_do_nome("ICARA"))
        self.assertEqual(chave_do_nome("Morro da Fumaça"),
                         chave_do_nome("MORRO DA FUMACA"))

    def test_filtros_de_busca_nao_duplicam_o_painel(self):
        """Filtro duplicado ocupa espaço e faz o usuário se perguntar
        se os dois são a mesma coisa."""
        from pathlib import Path
        from odoo.tools import file_path
        arq = Path(file_path("gz_clinica")) / "views" / \
            "partner_filtros_views.xml"
        conteudo = arq.read_text(encoding="utf-8")
        # Os filtros ficam ANTES do painel no arquivo.
        busca = conteudo[:conteudo.find("<searchpanel>")]
        for nome in ("gz_pacientes", "gz_funcionarios",
                     "gz_comissionados"):
            self.assertNotIn(
                'name="%s"' % nome, busca,
                "%s duplica o painel de Papéis." % nome)

    # ══════════════════════════════════════════════════════════════════
    # Recepção — defeito de 19/09/2026
    # ══════════════════════════════════════════════════════════════════
    def _recepcionista(self):
        return self.env["res.users"].create({
            "name": "Recep Filtros (teste)",
            "login": "recep.filtros.teste",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_recepcao").id,
            ])],
        })

    def test_recepcao_abre_o_cadastro_de_pacientes(self):
        """**A regressão que fechou a recepção inteira.**

        O painel deste módulo entra em `base.view_res_partner_filter`,
        que serve TODA lista de contatos — inclusive Clínica →
        Recepção → Cadastro de Pacientes.

        A seção `gz_contrato_id` aponta para `hr.contract.type`, cuja
        ACL exige RH. O `searchpanel` lê o comodel para montar a seção,
        então abrir o cadastro de pacientes devolvia "Erro de acesso —
        Tipo de contrato" para qualquer recepcionista.

        Contra o código antigo este teste FALHA: sem `groups`, o campo
        continua na arch resolvida de quem não é do RH.
        """
        recep = self._recepcionista()
        arch = self.Partner.with_user(recep).get_view(
            self.env.ref("base.view_res_partner_filter").id,
            "search")["arch"]
        self.assertNotIn(
            "gz_contrato_id", arch,
            "A seção de RH continua na busca da recepção — o "
            "searchpanel vai consultar hr.contract.type e falhar.")

    def test_rh_continua_vendo_a_secao(self):
        """A correção não pode cegar quem precisa do filtro RAIS."""
        rh = self.env["res.users"].create({
            "name": "RH Filtros (teste)",
            "login": "rh.filtros.teste",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("hr.group_hr_user").id,
            ])],
        })
        arch = self.Partner.with_user(rh).get_view(
            self.env.ref("base.view_res_partner_filter").id,
            "search")["arch"]
        # 26/09/2026: o RH separa CLT e PJ pelos PAPÉIS.
        self.assertIn("gz_papel_ids", arch)

    def test_recepcao_cadastra_paciente(self):
        """Os dois computes leem campo de RH e rodam no ambiente de
        quem grava — aqui, a recepção."""
        recep = self._recepcionista()
        p = self.Partner.with_user(recep).create(
            {"name": "Pac Recep (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        self.assertIn("paciente", self._codigos(p.sudo()))
