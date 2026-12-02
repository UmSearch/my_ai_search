// Only an explicitly built demo can bypass the sign-in screen.
export const DEMO_MODE = import.meta.env.MODE === "demo";
export const DEMO_USER = { id: "demo-admin", email: "presenter@example.invalid", role: "admin", is_active: true };

