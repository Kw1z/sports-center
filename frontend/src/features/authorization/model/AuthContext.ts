import { createContext } from "react";
import type { User } from "../../../shared/api/auth";
// Данные для изменения профиля
export type ProfileUpdateData = {
  full_name: string;
  email: string;
  phone: string | null;
};

// Данные, доступные через контекст авторизации
export type AuthContextValue = {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  signIn: (token: string) => Promise<User>;
  signOut: () => void;
  updateProfile: (data: ProfileUpdateData) => Promise<User>;
};

export const AuthContext = createContext<AuthContextValue | null>(null);

