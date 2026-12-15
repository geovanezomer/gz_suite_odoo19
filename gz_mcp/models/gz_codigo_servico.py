# -*- coding: utf-8 -*-
"""Código de tributação nacional do ISS → conta contábil.

**O que este arquivo aproveita.** Toda NFS-e traz um
``codigo_servico`` — o código de tributação nacional do ISS, definido
pela LC 116 e padronizado no Ambiente Nacional. Ele descreve O QUE foi
prestado, com muito mais precisão que a descrição em texto livre.

Uma leitura das 87 notas da Grão Pará mostrou nove códigos cobrindo
tudo, e cada um mapeando limpo para uma conta:

    040101  24 notas  R$ 57.016   serviços médicos → custo direto
    010701  16 notas  R$    603   suporte de TI    → serviços PJ
    070901   9 notas  R$    764   limpeza/resíduos → serviços PJ
    171901   8 notas  R$ 12.968   contabilidade    → serviços PJ
    110201   8 notas  R$  1.355   vigilância       → serviços PJ
    010901   8 notas  R$     66   streaming        → telefone/internet

**Por que isto vale mais que a memória por fornecedor.** A memória
aprende depois de três notas do MESMO fornecedor. O código de serviço
acerta na PRIMEIRA nota de um fornecedor novo — porque o que classifica
não é quem emitiu, é o que foi prestado.

Os dois se complementam: o código dá o palpite inicial, a memória
refina quando o mesmo fornecedor foge do padrão do código.

**Não é regra fiscal.** É atalho de classificação gerencial, e o
operador continua podendo trocar. Por isso o modelo é editável e não
vem de um data XML congelado.
"""
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


# Prefixo → (descrição, código da conta no plano)
#
# Os códigos contábeis são os do plano unificado desta base. A
# semeadura busca por CÓDIGO e pula o que não achar — base com
# outro plano simplesmente nasce sem o mapeamento, e o operador
# cadastra o dele.
GZ_PADRAO = [
    # ── SAÚDE — o custo direto da operação ────────────────────────
    #
    # Repasse a profissional é CUSTO DIRETO, não despesa: é o que
    # forma a margem bruta do procedimento. Tratá-lo como despesa
    # administrativa inflaria a margem e esconderia que o custo
    # cresce junto com o faturamento.
    #
    # Volume real nas 892 notas lidas: 040101 (medicina, 63 notas),
    # 040301 (consultas, 25), 040303 (25), 040802 (fisioterapia, 8),
    # 041601 (psicologia, 9). Juntos passam de R$ 600 mil.
    ("0401", "Medicina e biomedicina", "3.01.01.03.01.03"),
    ("0402", "Análises clínicas e laboratório", "3.01.01.03.01.03"),
    ("0403", "Hospitais, clínicas e consultas", "3.01.01.03.01.03"),
    ("0404", "Instrumentação cirúrgica", "3.01.01.03.01.03"),
    ("0405", "Acupuntura", "3.01.01.03.01.03"),
    ("0406", "Enfermagem", "3.01.01.03.01.03"),
    ("0408", "Terapia ocupacional e fisioterapia", "3.01.01.03.01.03"),
    ("0409", "Terapias diversas", "3.01.01.03.01.03"),
    ("0412", "Odontologia", "3.01.01.03.01.03"),
    ("0413", "Ortóptica", "3.01.01.03.01.03"),
    ("0414", "Próteses", "3.01.01.03.01.03"),
    ("0416", "Psicanálise e psicologia", "3.01.01.03.01.03"),
    ("0417", "Casas de repouso", "3.01.01.03.01.03"),
    ("0422", "Planos de saúde", "3.01.01.03.01.03"),

    # ── SERVIÇOS DE TERCEIROS — apoio, não operação clínica ───────
    ("0107", "Suporte técnico e TI", "3.01.01.07.01.04"),
    ("0108", "Planejamento e informática", "3.01.01.07.01.04"),
    ("1102", "Vigilância e segurança", "3.01.01.07.01.04"),
    ("1719", "Contabilidade e auditoria", "3.01.01.07.01.04"),
    ("1713", "Assessoria e consultoria", "3.01.01.07.01.04"),
    ("1714", "Advocacia", "3.01.01.07.01.04"),
    ("1701", "Assessoria e consultoria em geral", "3.01.01.07.01.04"),
    ("1702", "Apoio administrativo e datilografia", "3.01.01.07.01.04"),
    ("1704", "Recrutamento e seleção", "3.01.01.07.01.04"),
    ("1705", "Fornecimento de mão de obra", "3.01.01.07.01.04"),
    ("0709", "Limpeza e resíduos", "3.01.01.07.01.04"),
    ("0710", "Limpeza e conservação", "3.01.01.07.01.04"),
    ("0713", "Dedetização e desinfecção", "3.01.01.07.01.04"),
    ("2401", "Chaveiro e serviços diversos", "3.01.01.07.01.04"),

    # ── COMUNICAÇÃO ──────────────────────────────────────────────
    # 010900/010901 apareceram 31 vezes, sempre valor pequeno:
    # streaming, provedor, conteúdo digital.
    ("0109", "Provedor, streaming e conteúdo", "3.01.01.07.01.38"),
    ("3101", "Telecomunicações", "3.01.01.07.01.38"),
    ("1002", "Agenciamento e intermediação", "3.01.01.07.01.04"),

    # ── OBRA E MANUTENÇÃO PREDIAL ────────────────────────────────
    # 070202 (reforma de sala) somou R$ 41 mil numa empresa só.
    # Vale a atenção: obra pode ser IMOBILIZADO, não despesa, se
    # aumentar a vida útil do bem. O mapeamento manda para despesa
    # porque é o caso comum; obra grande merece decisão humana.
    ("0702", "Obras, reformas e construção", "3.01.01.07.01.19"),
    ("0705", "Reparação e conservação de bens", "3.01.01.07.01.19"),
    ("1405", "Pintura, lavação e restauração", "3.01.01.07.01.19"),
    ("1406", "Instalação e montagem de aparelhos",
     "3.01.01.07.01.19"),
    ("1411", "Tapeçaria e reforma de estofados",
     "3.01.01.07.01.19"),

    # ── EQUIPAMENTO E VEÍCULO ────────────────────────────────────
    # 140101 traz manutenção de VEÍCULO e de equipamento na mesma
    # rubrica — a nota da concessionária e a do encanador dividem o
    # código. O mapeamento aponta para equipamento porque é o mais
    # frequente; veículo o operador reclassifica, e a memória
    # aprende pelo fornecedor.
    ("1401", "Manutenção de máquinas e equipamentos",
     "3.01.01.07.01.49"),

    # ── MARKETING ────────────────────────────────────────────────
    ("1706", "Propaganda, publicidade e eventos",
     "3.01.01.07.01.20"),
    ("3701", "Artes e apresentações", "3.01.01.07.01.20"),

    # ── LOCAÇÃO E TRANSPORTE ─────────────────────────────────────
    ("0301", "Locação de bens móveis", "3.01.01.07.01.48"),
    ("1601", "Transporte de passageiros", "3.01.01.07.01.47"),

    # ── OUTROS ───────────────────────────────────────────────────
    ("0602", "Estética e cuidados pessoais", "3.01.01.07.01.04"),
    ("1305", "Composição gráfica e impressão", "3.01.01.07.01.04"),
]


class GzCodigoServicoConta(models.Model):
    """De um código de serviço da NFS-e para uma conta contábil."""

    _name = "gz.codigo.servico.conta"
    _description = "Código de serviço → conta contábil"
    _order = "codigo"
    _rec_name = "codigo"

    # Um modelo para as DUAS naturezas de nota.
    #
    # NFS-e traz código de tributação nacional do ISS; NF-e traz NCM.
    # São vocabulários diferentes para a mesma pergunta — "o que é
    # isto?" — e a resposta vai para o mesmo lugar: uma conta contábil.
    #
    # Separar em dois modelos duplicaria a busca por prefixo, a regra
    # de empresa, a tela e os testes. E o operador teria de saber, ao
    # procurar, se aquilo era produto ou serviço — que é justamente o
    # que ele quer descobrir.
    tipo = fields.Selection(
        [("servico", "Serviço (NFS-e)"), ("produto", "Produto (NF-e)")],
        string="Natureza", required=True, default="servico", index=True,
        help="Serviço usa o código de tributação do ISS; produto usa o "
             "NCM. O sistema procura no vocabulário certo conforme a "
             "nota que está lendo.")
    codigo = fields.Char(
        "Código", required=True, index=True,
        help="Serviço: código de tributação nacional do ISS, como vem "
             "na NFS-e. Produto: NCM, como vem na NF-e.\n\n"
             "Os dois aceitam PREFIXO, e o mais específico vence: "
             "'0401' casa com 040101 e 040102; '39' casa com todo o "
             "capítulo de plásticos, mas '3920' desvia a tira de "
             "poliéster para outra conta.")
    descricao = fields.Char("O que é", required=True)
    # SEM `domain` com `deprecated`: o campo NÃO EXISTE em
    # `account.account` no Odoo 19 — foi removido, e o domínio
    # referenciando-o derruba a carga da view com um ParseError que
    # aponta para a linha do <arch>, não para o modelo. Foram cinco
    # tentativas até achar.
    #
    # Conta arquivada já não aparece no seletor por padrão (`active`),
    # que é o que o `deprecated` fazia. Filtro redundante seria, aqui,
    # filtro quebrado.
    account_id = fields.Many2one(
        "account.account", string="Conta contábil", required=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa",
        default=lambda s: s.env.company,
        help="Em branco vale para todas — o código de serviço é "
             "nacional, e o plano de contas aqui é compartilhado.")
    # `active` e nao `ativo`: o Odoo trata este nome como especial —
    # dá o botão de arquivar, o filtro padrão da lista e o
    # `active_test` no ORM de graça. Um campo `ativo` em português
    # seria um booleano comum, e a busca teria de filtrar à mão em todo
    # lugar.
    active = fields.Boolean("Ativo", default=True)

    # `models.Constraint` e não `_sql_constraints`: na v19 a lista de
    # tuplas NÃO cria o índice no banco. A constraint existiria só no
    # papel, e a duplicidade que ela deveria impedir passaria — em
    # silêncio, que é o pior modo de uma defesa falhar.
    # `tipo` entra na chave: o mesmo número pode existir nos dois
    # vocabulários sem colidir. "0401" é serviço médico no ISS e não
    # significa nada em NCM — mas nada impede que um dia signifique.
    _codigo_empresa_unico = models.Constraint(
        "unique(tipo, codigo, company_id)",
        "Já existe um mapeamento para este código nesta empresa.",
    )

    @api.model
    def gz_semear_padrao(self):
        """Cadastra o mapeamento inicial, pulando o que não se aplica.

        Idempotente por (código, empresa): rodar de novo não duplica.
        Conta inexistente é PULADA — base com outro plano nasce sem o
        mapeamento, e o operador cadastra o dele, em vez de a carga
        quebrar.
        """
        Conta = self.env["account.account"].sudo()
        criados, sem_conta = 0, []
        for codigo, descricao, codigo_conta in GZ_PADRAO:
            if self.sudo().search_count([("tipo", "=", "servico"),
                                         ("codigo", "=", codigo)]):
                continue
            conta = Conta.search(
                [("code", "=", codigo_conta)], limit=1)
            if not conta:
                sem_conta.append(codigo_conta)
                continue
            self.sudo().create({
                "tipo": "servico",
                "codigo": codigo,
                "descricao": descricao,
                "account_id": conta.id,
                "company_id": False,
            })
            criados += 1
        _logger.info(
            "GZ código de serviço: %s mapeamento(s) criado(s).%s",
            criados,
            " Contas não encontradas: %s." % ", ".join(sorted(set(sem_conta)))
            if sem_conta else "")
        return criados

    @api.model
    def gz_semear_ncm(self):
        """Famílias de NCM lidas das notas REAIS desta base.

        Não é lista genérica de nomenclatura: saiu de 203 XMLs de
        entrada, 1.206 linhas de produto. O que aparece aqui é o que a
        Convsul compra.

        As contas ficam em BRANCO — o mapeamento é decisão contábil, e
        chutar produziria classificação errada com aparência de
        configurada. A semeadura só monta a lista para o operador
        completar na tela.
        """
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "gz_semear_ncm", self.env.uid)
        FAMILIAS = [
            ("9018", "Material odontológico e médico"),
            ("3004", "Medicamento e anestésico"),
            ("3005", "Material de curativo"),
            ("3006", "Material odontológico"),
            ("3920", "Material odontológico (tiras)"),
            ("4819", "Material odontológico (esterilização)"),
            ("4809", "Material odontológico (carbono)"),
            ("9033", "Manutenção de equipamento"),
            ("8544", "Elétrico e rede"),
            ("8536", "Elétrico e rede"),
            ("3917", "Elétrico (conduíte)"),
            ("3919", "Elétrico (fitas)"),
            ("7318", "Construção (fixação)"),
            ("3925", "Construção (buchas)"),
            ("6809", "Construção (gesso)"),
            ("27", "Combustível"),
            ("34", "Material de limpeza"),
            ("4818", "Copa (papel)"),
            ("4823", "Copa (filtros)"),
            ("3924", "Copa (utilidades)"),
            ("02", "Alimentação"),
            ("04", "Alimentação"),
            ("07", "Alimentação"),
            ("19", "Alimentação"),
            ("21", "Alimentação"),
            ("22", "Bebidas"),
        ]
        return FAMILIAS

    @api.model
    def gz_conta_do_codigo(self, codigo, company=None, tipo="servico"):
        """Conta para um código de serviço, ou vazio.

        Casa por PREFIXO, do mais específico para o mais genérico:
        ``040101`` tenta ``040101``, depois ``04010``, ``0401``, ``040``
        e ``04``. Assim um mapeamento de ``0401`` (serviços médicos)
        cobre todos os subitens sem precisar cadastrar cada um.

        Mapeamento da EMPRESA vence o global — a mesma clínica pode
        querer separar o que outra unidade agrupa.
        """
        codigo = (codigo or "").strip()
        if tipo == "produto":
            # Alguns emissores mandam "3920.20.19".
            codigo = "".join(c for c in codigo if c.isdigit())
        if not codigo:
            return self.env["account.account"]
        company = company or self.env.company

        # NCM tem níveis de 2 em 2 (capítulo, posição, subposição,
        # item). Descer de 1 em 1 testaria prefixos que não existem na
        # nomenclatura — "901" não é nível nenhum — e gastaria uma
        # consulta por tentativa inútil.
        #
        # Código de serviço não tem essa regra, então continua de 1 em 1.
        if tipo == "produto":
            tamanhos = [t for t in (8, 6, 4, 2) if t <= len(codigo)]
        else:
            tamanhos = range(len(codigo), 1, -1)

        for tamanho in tamanhos:
            prefixo = codigo[:tamanho]
            # SEM ordenar por company_id (26/09/2026): em ordem decrescente
            # o PostgreSQL põe os NULOS primeiro, e o mapeamento GLOBAL
            # vencia o da empresa — o oposto da regra. Escolhe explícito.
            registros = self.sudo().search([
                ("tipo", "=", tipo),
                ("codigo", "=", prefixo),
                ("active", "=", True),
                ("company_id", "in", (company.id, False)),
            ])
            registro = (registros.filtered("company_id")[:1]
                        or registros[:1])
            if registro:
                return registro.account_id
        return self.env["account.account"]


class AiToolClassificacao(models.Model):
    """A sugestão de conta, somando as fontes disponíveis.

    Três fontes, e a ordem entre elas não é arbitrária:

      1. **Código de serviço ou NCM** — o que a coisa É. Objetivo, vem
         do documento fiscal, não depende de histórico. Acerta na
         PRIMEIRA nota de um fornecedor novo.
      2. **Memória por fornecedor e item** — o que esta casa fez com
         este item deste fornecedor.
      3. **Memória por fornecedor** — o que esta casa costuma fazer com
         este fornecedor, quando o item é novo.

    Quando duas fontes concordam, a confiança sobe. Quando divergem,
    ambas são mostradas — e a divergência costuma ser informativa:
    fornecedor que vende coisas variadas produz exatamente isso, e a
    leitura de 203 XMLs desta base mostrou que isso é regra e não
    exceção. A mesma Dental Brasil emite odontológico, combustível e
    limpeza; a Dontotec fatura mão de obra e peça na MESMA nota.

    Nunca decide. Devolve as opções com a razão de cada uma.
    """
    _inherit = "ai.tool"

    def _gz_sugerir_conta_linha(self, codigo=None, tipo="servico",
                                partner=None, descricao=None, company=None,
                                move_type="in_invoice"):
        company = company or self.env.company
        fontes = []

        Mapa = self.env["gz.codigo.servico.conta"].sudo()
        conta = Mapa.gz_conta_do_codigo(codigo, company=company, tipo=tipo)
        if conta:
            fontes.append({
                "origem": "fiscal",
                "peso": 3,
                "account_id": conta.id,
                "conta": conta.display_name,
                "razao": _("%(rotulo)s %(cod)s") % {
                    "rotulo": "NCM" if tipo == "produto" else "Cód. serviço",
                    "cod": codigo or ""},
            })

        if partner:
            # AUDITORIA 07/09/2026: chamava `gz_consultar`, que NÃO
            # existe em `gz.conta.memoria` (existe em
            # `gz.conciliacao.memoria`, outro modelo). O `hasattr`
            # devolvia False e o bloco inteiro era pulado — o árbitro
            # perdia a fonte "histórico" e decidia só com a fiscal,
            # em silêncio, desde sempre.
            #
            # O método certo é `gz_sugerir`, e o formato de retorno
            # já batia com o que o código abaixo espera
            # (account_id, conta, ocorrencias) — era só o nome.
            #
            # Achado por verificador novo, escrito depois de um
            # `origem=` inexistente derrubar a base: chamada com
            # argumento ou nome que o método não tem só falha em
            # execução, e o `hasattr` transformava a falha em ausência
            # silenciosa.
            Memoria = self.env["gz.conta.memoria"].sudo()
            achado = None
            try:
                achado = Memoria.gz_sugerir(
                    partner, descricao=descricao, company=company,
                    move_type=move_type)
            except Exception:  # noqa: BLE001
                achado = None
            if achado and achado.get("account_id"):
                fontes.append({
                    "origem": "historico",
                    "peso": 2 if achado.get("ocorrencias", 0) >= 3 else 1,
                    "account_id": achado["account_id"],
                    "conta": achado.get("conta") or "",
                    "razao": _("Histórico: %(n)s vez(es) com este "
                               "fornecedor") % {
                                   "n": achado.get("ocorrencias", 0)},
                })

        if not fontes:
            return {"sugestoes": [], "convergem": False,
                    "orientacao": _(
                        "Nenhuma fonte reconhece esta linha. Classifique "
                        "manualmente — a memória aprende com a sua escolha "
                        "e sugere da próxima.")}

        convergem = len({f["account_id"] for f in fontes}) == 1 and \
            len(fontes) > 1
        fontes.sort(key=lambda f: -f["peso"])

        if convergem:
            orientacao = _(
                "As duas fontes apontam a MESMA conta. É a sugestão mais "
                "confiável que o sistema consegue dar.")
        elif len(fontes) > 1:
            orientacao = _(
                "As fontes DIVERGEM. O código fiscal diz o que a coisa é; "
                "o histórico diz o que esta casa costuma fazer com este "
                "fornecedor. Fornecedor que vende coisas variadas produz "
                "exatamente esta divergência — e aí o código fiscal "
                "costuma estar certo.")
        else:
            orientacao = fontes[0]["razao"]

        return {"sugestoes": fontes, "convergem": convergem,
                "orientacao": orientacao}
