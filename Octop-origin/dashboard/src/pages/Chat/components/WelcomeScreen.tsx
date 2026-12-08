import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { mascotPeekSrc } from "../../../assets/mascot";
import { useTheme } from "../../../context/ThemeContext";
import styles from "../index.module.less";

// Animated WebP keeps alpha on Safari; VP9 WebM alpha is unreliable there.
const MASCOT_TYPE = "/coxwork-mascot-type.webp";

function getRandomMascot(options: string[], current?: string): string {
  if (options.length <= 1) return options[0];
  let next = current;
  // Avoid picking the same image twice in a row.
  while (next === current) {
    next = options[Math.floor(Math.random() * options.length)];
  }
  return next as string;
}

interface WelcomeScreenProps {
  agentName?: string | null;
  welcomeSuffix?: string | null;
  hideMascot?: boolean;
  isTeam?: boolean;
}

export default function WelcomeScreen({
  agentName,
  welcomeSuffix,
  hideMascot = false,
  isTeam = false,
}: WelcomeScreenProps) {
  const { t } = useTranslation();
  const { isDark } = useTheme();
  // Peek image follows the theme (light/dark PNG pair); the click-to-switch
  // pool mixes it with the typing webp.
  const mascotOptions = useMemo(
    () => [mascotPeekSrc(isDark), MASCOT_TYPE],
    [isDark],
  );
  const [mascotSrc, setMascotSrc] = useState<string>(mascotOptions[0]);
  // Follow theme switches immediately.
  const [lastDark, setLastDark] = useState(isDark);
  if (isDark !== lastDark) {
    setLastDark(isDark);
    setMascotSrc(mascotOptions.find((src) => src.startsWith("/coxwork-mascot-peek")) ?? mascotOptions[0]);
  }

  const handleMascotClick = () => {
    setMascotSrc((prev) => getRandomMascot(mascotOptions, prev));
  };

  const showMascot = !hideMascot;

  return (
    <div className={styles.welcome}>
      <div className={styles.welcomeInner}>
        <div className={styles.welcomeHeading}>
          {showMascot && (
            <img
              className={styles.welcomeMascot}
              src={mascotSrc}
              alt=""
              draggable={false}
              onClick={handleMascotClick}
              role="button"
              tabIndex={0}
              title={t("chatWelcome.mascotSwitchHint")}
              aria-label="Octop mascot"
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  handleMascotClick();
                }
              }}
            />
          )}
          <h1 className={styles.welcomeTitle}>
            {isTeam
              ? t("chatWelcome.teamHeading", {
                  name: agentName?.trim() || t("chatWelcome.teamNameFallback"),
                })
              : t("chatWelcome.greeting")}
          </h1>
          <p className={styles.welcomeSubtitle}>
            {isTeam ? (
              <span className={styles.welcomeSubtitleText}>
                {welcomeSuffix ?? t("chatWelcome.descriptionWithTeamSuffix")}
              </span>
            ) : agentName ? (
              <>
                <span className={styles.welcomeAgentLine}>
                  <span className={styles.welcomeAgentMention}>
                    @{agentName}
                  </span>
                </span>
                {welcomeSuffix ? (
                  <span className={styles.welcomeSubtitleText}>
                    {welcomeSuffix}
                  </span>
                ) : null}
              </>
            ) : (
              t("chatWelcome.description")
            )}
          </p>
        </div>
      </div>
    </div>
  );
}
