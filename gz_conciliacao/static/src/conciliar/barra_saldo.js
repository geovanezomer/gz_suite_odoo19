import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { usePopover } from "@web/core/popover/popover_hook";
import { centavos, mensagemErro } from "./conciliar_model";
import { dataCurta, dinheiro } from "./formatos";

/** Labels of `saldo().explicacao` (services/saldo.py CHAVES_EXPLICACAO, same order). */
const ROTULOS_EXPLICACAO = [
    ["nao_conciliadas", _t("Lines the bank has not informed yet")],
    ["sem_extrato", _t("Entries on the bank account without a bank line")],
    ["duplicadas_suspeitas", _t("Possible duplicate lines")],
    ["fora_do_razao", _t("Lines whose entry differs from the bank")],
    ["saldo_inicial", _t("Opening balance and older lines")],
    ["nao_explicado", _t("Not explained (gap between files)")],
];

/**
 * Popover (not a modal) opened by clicking "Difference" (V18): what makes the
 * bank balance differ from the ledger balance, item by item; it adds up to the
 * difference by construction (T13).
 */
export class ExplicacaoSaldo extends Component {
    static template = "gz_conciliacao.ExplicacaoSaldo";
    static props = { carregar: Function, moeda: { optional: true }, close: Function };

    setup() {
        this.state = useState({ dados: null, erro: null });
        onWillStart(async () => {
            try {
                this.state.dados = await this.props.carregar();
            } catch (error) {
                this.state.erro = mensagemErro(error).mensagem;
            }
        });
    }

    get itens() {
        const exp = this.state.dados?.explicacao || {};
        return ROTULOS_EXPLICACAO.filter(([chave]) => centavos(exp[chave]) !== 0).map(([chave, rotulo]) => ({
            chave,
            rotulo,
            valor: dinheiro(exp[chave], this.props.moeda),
        }));
    }

    get diferenca() {
        return dinheiro(this.state.dados?.diferenca || 0, this.props.moeda);
    }
}

/** Bank × system × difference and progress; `aria-live="polite"`. */
export class BarraSaldo extends Component {
    static template = "gz_conciliacao.BarraSaldo";
    static props = { model: Object };

    setup() {
        this.model = useState(this.props.model);
        this.textoOk = _t("balance matches");
        this.textoAlerta = _t("balance differs");
        this.popover = usePopover(ExplicacaoSaldo, { position: "bottom" });
    }

    get saldo() {
        return this.model.saldo;
    }

    /** Bank and difference only with exactly one account in scope (T10). */
    get comSaldo() {
        return this.model.saldoConhecido;
    }

    get banco() {
        return dinheiro(this.saldo.banco);
    }

    get sistema() {
        return dinheiro(this.saldo.sistema);
    }

    get diferenca() {
        return dinheiro(this.saldo.diferenca);
    }

    get diferencaZero() {
        return centavos(this.saldo.diferenca) === 0;
    }

    get dataSaldo() {
        return dataCurta(this.saldo.data_saldo);
    }

    get progresso() {
        return this.saldo.progresso || { feitas: 0, total: 0 };
    }

    get percentual() {
        const { feitas, total } = this.progresso;
        return total ? Math.round((100 * feitas) / total) : 0;
    }

    get textoProgresso() {
        const { feitas, total } = this.progresso;
        return _t("%(feitas)s of %(total)s reconciled · %(faltam)s left", {
            feitas,
            total,
            faltam: Math.max(total - feitas, 0),
        });
    }

    /** Without a single account the bank balance is unknown: say how to see it. */
    get convite() {
        return this.model.diarioUnico
            ? _t("The bank has not informed a balance for this account yet: import a statement with the closing balance.")
            : _t("Choose one bank account to see its balance.");
    }

    abrirExplicacao(ev) {
        if (this.popover.isOpen) {
            this.popover.close();
            return;
        }
        this.popover.open(ev.currentTarget, {
            carregar: () => this.model.explicarSaldo(),
        });
    }
}
