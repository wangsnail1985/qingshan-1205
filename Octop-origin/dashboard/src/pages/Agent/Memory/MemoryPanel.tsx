import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import {
  legacyCarePaths,
  memoryPaths,
  type MemoryArea,
} from "../../../routes/memoryPaths";
import { userCan } from "../../../utils/permissions";
import MemoryWorkspace from "./MemoryWorkspace";

interface Props {
  fill?: boolean;
}

/**
 * Entry point of the account memory page.
 *
 * The page is a workspace of routes (overview / library / conversations /
 * settings), like the upstream v1.0.3 memory page. There is no expert to
 * pick: memory belongs to the signed-in account, so the panel only decides
 * which area of the workspace to show.
 */
export default function MemoryEntry({ fill = true }: Props) {
  const user = useCurrentUser();
  const location = useLocation();
  const navigate = useNavigate();
  const canUseMemory = userCan(user, "memory");
  const path = location.pathname.replace(/\/$/, "");

  const legacyTarget =
    path === legacyCarePaths.care || path === legacyCarePaths.proactive
      ? memoryPaths.care
      : path === legacyCarePaths.episodes ||
          path === legacyCarePaths.libraryEpisodes
        ? memoryPaths.episodes
        : null;
  if (legacyTarget) {
    return (
      <Navigate
        replace
        to={{ pathname: legacyTarget, search: location.search }}
      />
    );
  }

  if (!canUseMemory) return null;

  const match = (Object.keys(memoryPaths) as MemoryArea[]).find(
    (key) => memoryPaths[key] === path,
  );
  const area: MemoryArea = match ?? "overview";

  return (
    <MemoryWorkspace
      area={area}
      fill={fill}
      onNavigate={(next, anchor) =>
        navigate({
          pathname: memoryPaths[next],
          search: location.search,
          hash: anchor ?? "",
        })
      }
    />
  );
}
