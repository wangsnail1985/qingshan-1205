import cx from "classnames";

import { mascotEmptySrc } from "../../assets/mascot";
import { useTheme } from "../../context/ThemeContext";
import styles from "./EmptyState.module.less";

interface OctopEmptyMascotProps {
  className?: string;
  /** Square edge in px; default 160. */
  size?: number;
}

/**
 * Octop empty-state mascot image with shared sizing.
 * Use inside custom empty UIs or pass as ``EmptyState`` icon /
 * antd ``Empty`` ``image``. The image variant follows the theme
 * (light/dark PNG pairs).
 */
export function OctopEmptyMascot({
  className,
  size = 160,
}: OctopEmptyMascotProps) {
  const { isDark } = useTheme();
  return (
    <img
      src={mascotEmptySrc(isDark)}
      alt=""
      draggable={false}
      className={cx(styles.mascot, className)}
      style={size === 160 ? undefined : { width: size, height: size }}
    />
  );
}
