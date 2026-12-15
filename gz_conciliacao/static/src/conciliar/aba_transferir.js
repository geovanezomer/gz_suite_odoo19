import { Component, useState } from "@odoo/owl";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { useService } from "@web/core/utils/hooks";
import { useFocoCampo } from "./foco_campo";
import { dataCurta, dinheiroComSinal } from "./formatos";

/**
 * Destination account (own journals or paired companies), other end found or
 * waiting. A transfer between companies may come without a destination
 * journal (T10: the engine proposes the paired company and, when it is
 * already imported, the other end); the user can still pick another account.
 */
export class AbaTransferir extends Component {
    static template = "gz_conciliacao.AbaTransferir";
    static components = { RecordSelector };
    static props = { model: Object };

    setup() {
        this.model = useState(this.props.model);
        this.orm = useService("orm");
        this.state = useState({ trocar: false });
        this.destinoRef = useFocoCampo(() => this.model, "editar", "destino");
    }

    get proposta() {
        return this.model.propostas.transferir;
    }

    get par() {
        return this.model.detalhe?.par || null;
    }

    /** The other end is known but the user cannot see its company (T10 item 11). */
    get parSemAcesso() {
        return Boolean(this.par && this.par.valor === false);
    }

    get dominio() {
        const proprio = this.model.detalhe?.linha?.journal?.id;
        const dominio = [["type", "in", ["bank", "cash"]]];
        if (proprio) {
            dominio.push(["id", "!=", proprio]);
        }
        return dominio;
    }

    get entreEmpresas() {
        const minha = this.model.linhaAtual?.empresa?.id;
        const destino = this.proposta.company_destino_id || this.par?.empresa?.id;
        return Boolean(destino && minha && destino !== minha);
    }

    /** Between companies without a chosen journal: show the company, not an empty selector. */
    get destinoEmpresa() {
        return Boolean(this.proposta.company_destino_id && !this.proposta.journal_destino_id && !this.state.trocar);
    }

    get rotuloDestino() {
        const par = this.par;
        if (par?.journal?.nome) {
            return `${par.journal.nome}${par.empresa?.sigla ? ` (${par.empresa.sigla})` : ""}`;
        }
        if (par?.empresa?.sigla) {
            return par.empresa.sigla;
        }
        return this.model.detalhe?.sugestao?.alvo?.descricao || "";
    }

    data(valor) {
        return dataCurta(valor);
    }

    valor(v) {
        return dinheiroComSinal(v, this.model.linhaAtual?.moeda);
    }

    async onDestino(id) {
        let companyId = false;
        if (id) {
            try {
                const [diario] = await this.orm.read("account.journal", [id], ["company_id"]);
                companyId = diario?.company_id?.[0] || false;
            } catch {
                companyId = false;
            }
        }
        this.model.definirDestino(id, companyId);
    }
}
