import { useState } from "react";
import { BarChart3, RadioTower, Route } from "lucide-react";

const stages = [
  {
    label: "Live netwerk",
    description: "Verbind actuele spoorfeeds.",
    icon: RadioTower,
  },
  {
    label: "Slimme analyse",
    description: "Maak patronen en risico's zichtbaar.",
    icon: BarChart3,
  },
  {
    label: "Gerichte actie",
    description: "Plan, volg en rapporteer vanuit één cockpit.",
    icon: Route,
  },
] as const;

export function RailNetworkIllustration() {
  const [activeStage, setActiveStage] = useState(0);
  return (
    <section className="spoor-network-illustration" aria-label="Interactieve illustratie van de SpoorTracker-datastroom">
      <div className="spoor-network-illustration__nodes" role="group" aria-label="Ontdek de platformstappen">
        <span className="spoor-network-illustration__track" aria-hidden="true">
          <span className="spoor-network-illustration__pulse" />
        </span>
        {stages.map((stage, index) => {
          const Icon = stage.icon;
          return (
            <button
              key={stage.label}
              type="button"
              aria-pressed={index === activeStage}
              onClick={() => setActiveStage(index)}
            >
              <span className="spoor-network-illustration__marker">
                <Icon aria-hidden="true" />
              </span>
              <span>{stage.label}</span>
            </button>
          );
        })}
      </div>
      <p className="spoor-network-illustration__description" aria-live="polite">
        {stages[activeStage].description}
      </p>
    </section>
  );
}
