const themes = {
  pt: [
    "hábitos e rotina",
    "bem-estar",
    "relacionamentos",
    "trabalho e criatividade",
    "aprendizagem",
    "natureza",
    "viagens",
    "tecnologia",
    "esporte",
    "reflexão",
    "renda extra",
  ],
  en: [
    "habits and daily routine",
    "well-being",
    "relationships",
    "work and creativity",
    "learning",
    "nature",
    "travel",
    "technology",
    "sports",
    "reflection",
    "extra income",
  ],
  es: [
    "hábitos y rutina",
    "bienestar",
    "relaciones",
    "trabajo y creatividad",
    "aprendizaje",
    "naturaleza",
    "viajes",
    "tecnología",
    "deporte",
    "reflexión",
    "ingresos extra",
  ],
  de: [
    "Gewohnheiten und Alltag",
    "Wohlbefinden",
    "Beziehungen",
    "Arbeit und Kreativität",
    "Lernen",
    "Natur",
    "Reisen",
    "Technologie",
    "Sport",
    "Nachdenken",
    "Nebenverdienst",
  ],
  fr: [
    "habitudes et routine",
    "bien-être",
    "relations",
    "travail et créativité",
    "apprentissage",
    "nature",
    "voyages",
    "technologie",
    "sport",
    "réflexion",
    "revenu complémentaire",
  ],
  it: [
    "abitudini e routine",
    "benessere",
    "relazioni",
    "lavoro e creatività",
    "apprendimento",
    "natura",
    "viaggi",
    "tecnologia",
    "sport",
    "riflessione",
    "entrate extra",
  ],
};
export const themeLabelsFor = language => themes[language].map(label => label[0].toUpperCase() + label.slice(1));
export const themeLabels = themeLabelsFor('pt');

const wellness = {
  pt: "Na hora de planejar as refeições da semana, comece por um prato de que você gosta. Que legume da estação combinaria com ele? Anote o que precisa comprar e escolha um dia para experimentar. Se cuidar do peso faz parte dos seus planos, um nutricionista pode ajudar a adaptar as escolhas ao seu gosto e à sua rotina.",
  en: "When planning this week's meals, start with a dish you enjoy. Which vegetable is in season and would go well with it? Make a shopping list and pick a day to try it. If managing your weight is one of your goals, a registered dietitian can help you find choices that suit your tastes and routine.",
  es: "Al planear las comidas de la semana, empieza por un plato que te guste. ¿Qué verdura de temporada quedaría bien con él? Anota lo que necesitas y elige un día para probarlo. Si cuidar tu peso forma parte de tus planes, un profesional de la nutrición puede ayudarte a adaptar tus elecciones a tus gustos y a tu rutina.",
  de: "Beginne deinen Speiseplan für die Woche mit einem Gericht, das du magst. Welches Gemüse hat gerade Saison und würde dazu passen? Schreib eine Einkaufsliste und such dir einen Tag zum Ausprobieren aus. Wenn du auf dein Gewicht achten möchtest, kann eine Ernährungsfachkraft dir helfen, passende Ideen für deinen Alltag zu finden.",
  fr: "Pour préparer les repas de la semaine, partez d’un plat que vous aimez. Quel légume de saison irait bien avec lui ? Notez les ingrédients et choisissez un jour pour essayer. Si vous souhaitez prendre soin de votre poids, un diététicien peut vous aider à trouver des idées adaptées à vos goûts et à votre quotidien.",
  it: "Per organizzare i pasti della settimana, parti da un piatto che ti piace. Quale verdura di stagione ci starebbe bene? Scrivi la lista della spesa e scegli un giorno per provarlo. Se tra i tuoi obiettivi c’è la gestione del peso, un professionista della nutrizione può aiutarti a trovare scelte adatte ai tuoi gusti e alle tue abitudini.",
};

const extraIncome = {
  pt: "Um bolo por encomenda pode ser uma forma de renda extra. Antes de dar o preço, anote o custo dos ingredientes, da embalagem e o tempo de preparo. Combine o valor e a data de entrega com o cliente. Depois da primeira encomenda, veja quanto entrou, quanto sobrou e se vale a pena repetir.",
  en: "Baking a cake to order is one way to explore extra income. Before giving a price, write down the cost of the ingredients and the box, and how long the baking takes. Agree on a price and delivery date with the customer. After the first order, compare your earnings with your costs and decide whether you would do it again.",
  es: "Preparar un pastel por encargo puede ser una forma de obtener ingresos extra. Antes de ponerle precio, anota el coste de los ingredientes y del envase, y cuánto tiempo lleva prepararlo. Acuerda el precio y la fecha de entrega con el cliente. Después del primer pedido, revisa cuánto quedó tras cubrir los gastos y decide si te compensa repetir.",
  de: "Ein Kuchen auf Bestellung kann ein erster Schritt zu einem Nebenverdienst sein. Notiere die Kosten für Zutaten und Verpackung sowie die Zeit, die du brauchst. Vereinbare den Preis und den Liefertermin mit dem Kunden. Schau nach dem ersten Auftrag, was nach Abzug der Kosten übrig bleibt und ob sich ein weiterer Auftrag für dich lohnt.",
  fr: "Faire un gâteau sur commande est une piste de revenu complémentaire. Avant de fixer le prix, notez le coût des ingrédients, de la boîte et le temps de préparation. Convenez du prix et de la date de livraison avec le client. Après la première commande, regardez ce qu’il vous reste une fois les frais déduits et décidez si vous souhaitez recommencer.",
  it: "Preparare una torta su ordinazione può essere un modo per ottenere un’entrata extra. Prima di fissare il prezzo, annota il costo degli ingredienti, della confezione e il tempo necessario. Concorda il prezzo e la consegna con il cliente. Dopo il primo ordine, controlla quanto rimane dopo le spese e decidi se vale la pena ripetere.",
};

export function scriptFor(theme, language = "pt") {
  if (
    !Number.isInteger(Number(theme)) ||
    Number(theme) < 0 ||
    Number(theme) >= themeLabels.length
  )
    throw Error("Tema inválido");
  const lang = themes[language] ? language : "pt",
    subject = themes[lang][Number(theme)];
  if (Number(theme) === 1) return wellness[lang];
  if (Number(theme) === 10) return extraIncome[lang];
  const lines = {
    pt: `Vamos falar de ${subject}. Há sempre algo novo para observar na vida cotidiana. Uma ideia começa pequena, encontra espaço e ganha forma. Vamos prestar atenção aos detalhes, aprender com a experiência e criar com curiosidade.`,
    en: `Let’s talk about ${subject}. There is always something new to notice in everyday life. An idea starts small, finds its place, and takes shape. Let us pay attention to the details, learn from experience, and create with curiosity.`,
    es: `Hablemos de ${subject}. Siempre hay algo nuevo que observar en la vida cotidiana. Una idea comienza pequeña, encuentra su espacio y toma forma. Prestemos atención a los detalles y aprendamos de la experiencia.`,
    de: `Heute geht es um ${subject}. Im Alltag gibt es immer etwas Neues zu entdecken. Eine Idee beginnt klein, findet ihren Platz und nimmt Gestalt an. Wir achten auf die Details und lernen aus Erfahrung.`,
    fr: `Parlons de ${subject}. Il y a toujours quelque chose de nouveau à observer dans la vie quotidienne. Une idée commence petite, trouve sa place et prend forme. Observons les détails et apprenons de nos expériences.`,
    it: `Oggi parliamo di ${subject}. C’è sempre qualcosa di nuovo da osservare nella vita quotidiana. Un’idea nasce piccola, trova il suo spazio e prende forma. Osserviamo i dettagli e impariamo dalle esperienze.`,
  };
  return lines[lang];
}
