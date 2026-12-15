# -*- coding: utf-8 -*-
"""Importação de extrato: o diário passa a ser obrigatório.

O ``import.bank.statement`` do `base_accounting_kit` declara
``attachment`` como obrigatório e ``journal_id`` não — mas usa o diário
em treze pontos da importação, para criar a linha de extrato, o
lançamento e a conciliação.

O resultado, quando o operador não escolhe: o wizard aceita, o arquivo
é lido, e o ORM estoura no meio da gravação com

    Valor obrigatório ausente para o campo 'Diário' (journal_id).
    Modelo: 'Lançamento de Diário' (account.move)

Que é verdade e não ajuda ninguém. Quem está importando um extrato do
Santander não tem por que saber o que `account.move` tem a ver com
isso, nem que o campo em falta é o da tela anterior.

Duas mudanças, ambas de apresentação:

* ``required=True`` no campo — o navegador impede o envio e aponta o
  campo, em vez de deixar a descoberta para o servidor;
* uma verificação no início da importação, com mensagem que diz o que
  fazer — porque validação de formulário não vale para chamada por
  código, e este wizard também é acionado por outros caminhos.

Não alteramos a lógica de importação do módulo de terceiros. Só o
momento e o texto da recusa.
"""
import base64
import csv
import io
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# <BANKACCTFROM><ACCTID> — a conta a que o extrato pertence.
_RE_ACCTID = re.compile(r"<ACCTID>\s*([^\s<]+)", re.IGNORECASE)
_RE_BANKID = re.compile(r"<BANKID>\s*([^\s<]+)", re.IGNORECASE)


class ImportBankStatement(models.TransientModel):
    _inherit = "import.bank.statement"

    journal_id = fields.Many2one(
        required=True,
        string="Diário bancário",
        help="A conta em que este extrato será importado. Cada banco e "
             "cada empresa tem o seu — confira antes de importar, "
             "porque as linhas ficam vinculadas a ele.")

    @api.model
    def default_get(self, campos):
        """Preenche o diário quando a tela foi aberta a partir de um.

        Abrir a importação de dentro do diário e ter de escolhê-lo de
        novo é uma pergunta cuja resposta o sistema já tem.
        """
        valores = super().default_get(campos)
        if valores.get("journal_id"):
            return valores

        contexto = self.env.context
        diario = (contexto.get("default_journal_id")
                  or contexto.get("journal_id"))
        if not diario and contexto.get("active_model") == "account.journal":
            diario = contexto.get("active_id")
        if diario:
            valores["journal_id"] = diario
        return valores

    # ==================================================================
    # A conta do arquivo tem de ser a conta escolhida
    #
    # Mesmo princípio da conferência de CNPJ na importação de XML da
    # Focus: o documento diz a quem pertence, e o sistema recusa quando
    # não bate com o destino.
    #
    # Sem isso, importar o extrato de Içara no diário de Imbituba é um
    # clique errado numa lista de cinco diários com nomes parecidos. E
    # o estrago não avisa: as linhas entram, conciliam contra títulos da
    # empresa errada, e a diferença só aparece quando alguém compara o
    # saldo contábil com o extrato do banco — semanas depois, com
    # lançamentos em cima.
    # ==================================================================
    @staticmethod
    def _gz_digitos(valor):
        return re.sub(r"\D", "", valor or "")

    def _gz_conta_do_arquivo(self):
        """(acctid, bankid) do OFX, ou (None, None).

        Lê por expressão regular em vez de parser XML porque OFX 1.x é
        SGML: as tags não fecham, e todo parser estrito recusa o arquivo
        que o Santander e o Bradesco exportam.

        Só OFX tem essa identificação. CSV, XLSX e QIF não declaram
        conta — para esses a conferência não acontece, e isso está dito
        na mensagem em vez de silenciosamente ignorado.
        """
        self.ensure_one()
        if not self.attachment:
            return None, None
        nome = (self.file_name or "").lower()
        if not nome.endswith(".ofx"):
            return None, None
        try:
            bruto = base64.b64decode(self.attachment)
            texto = bruto.decode("latin-1", errors="replace")
        except Exception:  # noqa: BLE001
            _logger.warning("Importação de extrato: arquivo ilegível",
                            exc_info=True)
            return None, None
        acct = _RE_ACCTID.search(texto)
        bank = _RE_BANKID.search(texto)
        return (acct.group(1) if acct else None,
                bank.group(1) if bank else None)

    def _gz_conferir_conta(self):
        """Recusa quando o extrato não é da conta escolhida."""
        self.ensure_one()
        acctid, _bankid = self._gz_conta_do_arquivo()
        if not acctid:
            return

        cadastrada = self.journal_id.bank_account_id
        if not cadastrada:
            raise UserError(_(
                "O diário '%(diario)s' não tem conta bancária cadastrada, "
                "e por isso não é possível conferir se este extrato é "
                "dele.\n\n"
                "O arquivo declara a conta %(arquivo)s. Cadastre a conta "
                "no diário antes de importar — a conferência existe para "
                "impedir que o extrato de uma empresa entre na conta de "
                "outra."
            ) % {"diario": self.journal_id.name, "arquivo": acctid})

        do_arquivo = self._gz_digitos(acctid)
        do_cadastro = self._gz_digitos(cadastrada.acc_number)
        if not do_cadastro:
            return

        # Comparação por sufixo, e não igualdade.
        #
        # O OFX do Santander manda agência e conta grudadas —
        # "2494130008764" para a agência 2494, conta 13000876-4 — e o
        # cadastro guarda só a conta, com o dígito separado por hífen.
        # Exigir igualdade recusaria todo extrato legítimo; comparar o
        # sufixo aceita os dois formatos e continua distinguindo contas
        # diferentes.
        bate = (do_arquivo.endswith(do_cadastro)
                or do_cadastro.endswith(do_arquivo))
        if bate:
            return

        raise UserError(_(
            "Este extrato NÃO é da conta selecionada.\n\n"
            "• O arquivo pertence à conta: %(arquivo)s\n"
            "• O diário '%(diario)s' é da conta: %(cadastro)s\n"
            "• Empresa do diário: %(empresa)s\n\n"
            "Escolha o diário correspondente à conta do arquivo. "
            "Importar aqui misturaria movimento de uma empresa na "
            "contabilidade de outra, e desfazer isso depois exige "
            "apagar as linhas uma a uma."
        ) % {
            "arquivo": acctid,
            "diario": self.journal_id.name,
            "cadastro": cadastrada.acc_number,
            "empresa": self.journal_id.company_id.name,
        })

    # Colunas que identificam a linha de cabeçalho de verdade. Basta
    # uma delas na linha para que ela seja o começo dos dados.
    _GZ_COLUNAS = ("data", "hist", "valor", "lançamento", "lancamento")

    @api.model
    def _gz_converter_separador(self, texto):
        """Troca `;` por `,` — o importador não aceita outro separador.

        O `base_accounting_kit` chama `csv.DictReader(f)` sem informar
        `delimiter`, e o padrão do Python é vírgula. O CSV brasileiro
        usa ponto e vírgula, justamente porque a vírgula é o separador
        DECIMAL aqui.

        Com o delimitador errado, a linha inteira vira uma coluna só: o
        cabeçalho fica com um campo, tudo mais sobra na chave `None`
        como lista, e o importador quebra em `.strip()`.

        A conversão precisa reescrever o arquivo pelo próprio módulo
        `csv`, e não trocar caracteres no texto: os valores contêm
        vírgula decimal ("-5.800,26") e vírgula dentro de aspas. Trocar
        cegamente partiria cada valor em dois campos.

        O `csv.writer` cuida disso — ele coloca aspas em qualquer campo
        que contenha o novo separador.
        """
        amostra = texto[:2000]
        # Só converte se o `;` for mesmo o separador. Um arquivo já com
        # vírgula passa intacto; um com `;` só dentro do histórico
        # também, porque a contagem por linha não bateria.
        if amostra.count(";") <= amostra.count(","):
            return texto

        entrada = io.StringIO(texto)
        saida = io.StringIO()
        escritor = csv.writer(saida, delimiter=",", quoting=csv.QUOTE_ALL,
                              lineterminator="\r\n")
        for linha in csv.reader(entrada, delimiter=";"):
            escritor.writerow(linha)
        _logger.info(
            "Importação de extrato: separador ';' convertido para ',' "
            "em %s.", self.file_name)
        return saida.getvalue()

    @api.model
    def _gz_recortar_cabecalho(self, texto):
        """Descarta o que vem ANTES da linha de cabeçalho.

        O extrato do Santander começa com a identificação da conta:

            AGENCIA;"3339";CONTA;"130050968"
            <linha em branco>
            Data;Histórico;Documento;Valor (R$);Saldo (R$)

        O `csv.DictReader` toma a PRIMEIRA linha como cabeçalho. As
        colunas viram "AGENCIA", "3339", "CONTA", "130050968" — quatro,
        contra as cinco reais. A quinta sobra na chave `None` como
        LISTA, e o importador quebra ao chamar `.strip()` nela:

            AttributeError: 'list' object has no attribute 'strip'

        E o cabeçalho verdadeiro entra como primeira transação.

        Recortar aqui, junto com a codificação, porque é o mesmo
        problema: o arquivo que o banco entrega não é o que o
        importador genérico espera. Corrigir dentro dele significaria
        copiar duzentas linhas de módulo de terceiros.

        Se nenhuma linha parecer cabeçalho, o texto volta intacto —
        arquivo de outro banco, com outro formato, continua indo para o
        importador como antes.
        """
        linhas = texto.splitlines(keepends=True)
        for i, linha in enumerate(linhas[:10]):
            baixa = linha.lower()
            if sum(1 for c in self._GZ_COLUNAS if c in baixa) >= 2:
                if i:
                    _logger.info(
                        "Importação de extrato: %s linha(s) de "
                        "identificação descartada(s) antes do "
                        "cabeçalho.", i)
                return "".join(linhas[i:])
        return texto

    def _gz_normalizar_encoding(self):
        """Converte o arquivo para UTF-8 antes de o importador lê-lo.

        O `base_accounting_kit` faz `decode('utf-8-sig')` fixo. Extrato
        de banco brasileiro em CSV vem em ISO-8859-1 quase sempre — o
        "ó" de "Histórico" já basta para quebrar:

            'utf-8' codec can't decode byte 0xf3 in position 45

        E o erro aparece DEPOIS de escolher o arquivo e clicar em
        importar, sem dizer que o problema é codificação nem o que
        fazer. Quem recebe isso conclui que o arquivo está corrompido.

        Converter aqui, e não herdar o método: a leitura está no meio de
        um método de duzentas linhas do módulo de terceiros. Copiá-lo
        para mudar uma linha significaria manter uma cópia que diverge
        no primeiro upgrade deles, em silêncio.

        A ordem das tentativas importa. UTF-8 primeiro, porque arquivo
        já correto passa sem ser tocado. Depois latin-1, que é o padrão
        dos bancos brasileiros. cp1252 por último: ele decodifica
        QUALQUER byte sem erro, então testá-lo antes mascararia um
        arquivo realmente corrompido.
        """
        self.ensure_one()
        nome = (self.file_name or "").lower()
        if not nome.endswith(".csv") or not self.attachment:
            return

        bruto = base64.b64decode(self.attachment)
        for codec in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
            try:
                texto = bruto.decode(codec)
            except (UnicodeDecodeError, LookupError):
                continue
            if codec in ("utf-8-sig", "utf-8"):
                # Codificação certa não garante formato certo: o
                # recorte do cabeçalho vale para os dois casos.
                tratado = self._gz_converter_separador(
                    self._gz_recortar_cabecalho(texto))
                if tratado != texto:
                    self.attachment = base64.b64encode(
                        tratado.encode("utf-8-sig"))
                return
            _logger.info(
                "Importação de extrato: arquivo %s convertido de %s "
                "para UTF-8.", self.file_name, codec)
            self.attachment = base64.b64encode(
                self._gz_converter_separador(
                    self._gz_recortar_cabecalho(texto)
                ).encode("utf-8-sig"))
            return

        raise UserError(_(
            "Não foi possível ler o arquivo '%s'.\n\n"
            "Ele não está em nenhuma codificação conhecida (UTF-8, "
            "ISO-8859-1 ou Windows-1252). Verifique se o download do "
            "banco terminou por completo, ou exporte de novo."
        ) % self.file_name)

    def action_statement_import(self):
        """Recusa antes de ler o arquivo, e não no meio da gravação."""
        for wizard in self:
            if not wizard.journal_id:
                raise UserError(_(
                    "Escolha o diário bancário antes de importar.\n\n"
                    "É ele que diz de qual conta é este extrato — as "
                    "linhas ficam vinculadas a ele e não há como "
                    "corrigir depois sem apagar e importar de novo."))
            if wizard.journal_id.type != "bank":
                raise UserError(_(
                    "O diário '%s' não é do tipo banco.\n\n"
                    "Extrato bancário precisa ser importado num diário "
                    "de banco. Diário de caixa não recebe extrato: "
                    "dinheiro em espécie não tem arquivo a conciliar."
                ) % wizard.journal_id.name)
            wizard._gz_conferir_conta()
            wizard._gz_normalizar_encoding()
        return super().action_statement_import()
