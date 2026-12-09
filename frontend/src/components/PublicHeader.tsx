import { useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { Menu, X } from "lucide-react";
import { Brand, ThemeToggle } from "./ui";
export default function PublicHeader() {
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  return (
    <header className="site-header">
      <div className="wrap nav-wrap">
        <Brand />
        <nav
          className={open ? "public-nav open" : "public-nav"}
          id="site-navigation"
          aria-label="Main navigation"
          onClick={() => setOpen(false)}
        >
          <NavLink
            to="/"
            end
            className={loc.pathname === "/" && !loc.hash ? "selected" : ""}
          >
            Home
          </NavLink>
          <Link to="/#how">How It Works</Link>
          <NavLink to="/browse">Browse Items</NavLink>
          <Link to="/#about">About</Link>
          <Link className="menu-signin" to="/signin">
            Sign In
          </Link>
        </nav>
        <div className="nav-actions">
          <ThemeToggle />
          <span className="nav-divider" />
          <Link className="signin" to="/signin">
            Sign In
          </Link>
          <Link className="btn primary nav-start" to="/app">
            Get Started
          </Link>
          <button
            className="icon-button menu-toggle"
            aria-label="Toggle navigation"
            aria-expanded={open}
            aria-controls="site-navigation"
            onClick={() => setOpen(!open)}
          >
            {open ? <X /> : <Menu />}
          </button>
        </div>
      </div>
    </header>
  );
}
