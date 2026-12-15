/** @odoo-module **/
/**
 * Liga e desliga o Form UX em tempo de execução.
 *
 * O módulo de origem (`baha_form_ux`, LGPL-3) aplica o estilo assim
 * que é instalado — tudo-ou-nada, e desligar exige desinstalar e
 * reiniciar. Mudar a aparência de TODOS os formulários é decisão que
 * se toma testando, e testar exige poder voltar atrás em um clique.
 *
 * Aqui o CSS inteiro vive sob `body.gz_form_ux`; este arquivo só
 * acrescenta ou remove essa classe conforme a configuração publicada
 * no `session_info`. Sem a classe, as regras existem e não valem —
 * custo de alguns KB pela reversibilidade.
 */
import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";
import { WebClient } from "@web/webclient/webclient";

const CLASSE = "gz_form_ux";

patch(WebClient.prototype, {
    setup() {
        super.setup();
        // `document.body` já existe quando o WebClient monta; ainda
        // assim, falhar aqui não pode derrubar a interface — é
        // cosmético.
        try {
            document.body.classList.toggle(CLASSE, !!session.gz_form_ux);
        } catch {
            // Sem a classe, o sistema fica com a aparência padrão do
            // Odoo. Degradação correta.
        }
    },
});
