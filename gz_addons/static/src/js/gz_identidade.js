/** @odoo-module **/
/**
 * Identidade do sistema no cliente web.
 *
 * ESTUDO (07/09/2026): o `app_odoo_customize` faz isto sobrescrevendo
 * o render de QWeb no servidor, o que atropela qualquer template que
 * defina o próprio título e custa uma leitura de parâmetro por
 * render. Aqui o servidor só publica os valores no `session_info` e o
 * cliente decide o que fazer — que é onde a decisão pertence.
 */
import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";
import { UserMenu } from "@web/webclient/user_menu/user_menu";
import { WebClient } from "@web/webclient/webclient";

// ── Título da aba ────────────────────────────────────────────────
// O Odoo monta o título como "Registro - Odoo". Trocamos só o sufixo
// da marca, preservando a parte que identifica o registro aberto —
// quem trabalha com várias abas depende dela para se achar.
patch(WebClient.prototype, {
    setup() {
        super.setup();
        const nome = session.gz_system_name;
        if (nome) {
            this.title.setParts({ zopenerp: nome });
        }
    },
});

// ── Itens do menu do usuário que levam para fora ─────────────────
// Removidos por FILTRO no resultado, não por sobrescrita de cada
// item: se o Odoo renomear um item numa versão futura, o filtro para
// de casar e o item volta a aparecer — falha visível e inofensiva.
// Sobrescrever cada um daria erro de carregamento na mesma situação.
// AUDITORIA PRÉ-VPS (07/09/2026): os `id` foram conferidos no fonte
// do Odoo 19 (`addons/web/static/src/webclient/user_menu/
// user_menu_items.js`), não assumidos. A primeira versão usava
// `documentation`, que NÃO EXISTE — o filtro nunca casava e a opção
// não escondia nada, sem erro nenhum. Terceiro caso hoje do mesmo
// tipo: funcionalidade que parece pronta e não faz nada.
//
// Os ids reais e o que cada um é:
//   support      "Help"                — a documentação do Odoo
//   preferences  "My Preferences"      — senha e idioma DO USUÁRIO;
//                                        NUNCA escondido aqui
//   account      "My Odoo.com Account" — conta externa no odoo.com
//   shortcuts / install_pwa / logout   — deixados em paz
//
// Se um dia o Odoo renomear um id, o filtro deixa de casar e o item
// volta a aparecer: falha visível e inofensiva, que é o modo certo
// de errar para algo cosmético.
const OCULTAR = {
    support: "gz_ocultar_documentacao",
    account: "gz_ocultar_minha_conta",
};

patch(UserMenu.prototype, {
    getElements() {
        const itens = super.getElements();
        return itens.filter((item) => {
            const chave = OCULTAR[item.id];
            return !(chave && session[chave]);
        });
    },
});
