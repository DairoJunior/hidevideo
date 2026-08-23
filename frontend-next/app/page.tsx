const stages = ["Mídia", "Força", "Ajustes", "Destino", "Processamento"];

export default function Page() {
  return (
    <main aria-label="Configurar proteção" className="workspace-shell">
      <header className="workspace-header">
        <p className="eyebrow">HIDEVIDEO STUDIO</p>
        <h1>Prepare sua mídia com controle.</h1>
        <p>Um fluxo contínuo para enviar, configurar, processar e baixar seus arquivos.</p>
      </header>

      <nav aria-label="Etapas da proteção" className="stage-rail">
        {stages.map((stage, index) => (
          <div className={index === 0 ? "stage-item stage-item-active" : "stage-item"} key={stage}>
            <span aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
            <strong>{stage}</strong>
          </div>
        ))}
      </nav>

      <section className="workspace-card" aria-labelledby="workspace-title">
        <p className="eyebrow">ETAPA 01</p>
        <h2 id="workspace-title">Escolha vídeos ou imagens</h2>
        <p>O painel completo será habilitado conforme você avança pelas etapas.</p>
      </section>

      {process.env.NODE_ENV === "development" ? (
        <a className="legacy-link" href="http://127.0.0.1:8000">
          Abrir interface anterior
        </a>
      ) : null}
    </main>
  );
}
