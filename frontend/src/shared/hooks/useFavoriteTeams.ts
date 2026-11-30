import { useEffect, useState } from 'react';

const storageKey = 'score:favorite-teams';
const localEvent = 'score:favorite-teams:changed';

function readFavorites(): number[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(storageKey) || '[]');
    return Array.isArray(value) ? value.filter((id) => Number.isSafeInteger(id) && id > 0) : [];
  } catch {
    return [];
  }
}

export function useFavoriteTeams() {
  const [favoriteTeams, setFavoriteTeams] = useState(readFavorites);

  useEffect(() => {
    const onLocalChange = (event: Event) => setFavoriteTeams((event as CustomEvent<number[]>).detail);
    const onStorageChange = (event: StorageEvent) => {
      if (event.key === storageKey || event.key === null) setFavoriteTeams(readFavorites());
    };
    window.addEventListener(localEvent, onLocalChange);
    window.addEventListener('storage', onStorageChange);
    return () => {
      window.removeEventListener(localEvent, onLocalChange);
      window.removeEventListener('storage', onStorageChange);
    };
  }, []);

  const toggleFavorite = (teamId: number) => {
    const updated = favoriteTeams.includes(teamId)
      ? favoriteTeams.filter((id) => id !== teamId)
      : [...favoriteTeams, teamId];
    try {
      localStorage.setItem(storageKey, JSON.stringify(updated));
    } catch {
      // The selection stays available in the current page when browser storage is disabled.
    }
    window.dispatchEvent(new CustomEvent(localEvent, { detail: updated }));
  };

  return { favoriteTeams, toggleFavorite };
}
