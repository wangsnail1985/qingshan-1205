import { useTranslation } from "react-i18next";
import { mascotPeekSrc } from "../../../assets/mascot";
import { useTheme } from "../../../context/ThemeContext";
import styles from "../index.module.less";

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
  // Banner illustration follows the theme (light/dark PNG pair).
  const mascotSrc = mascotPeekSrc(isDark);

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
