import React from "react";

class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error("ErrorBoundary caught:", error, info);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="error-boundary" role="alert">
          <h2>Что-то пошло не так</h2>
          <p>Не удалось показать страницу. Попробуйте снова или перезагрузите её.</p>
          <div className="error-boundary__actions">
            <button type="button" onClick={() => this.setState({ error: null })}>Попробовать снова</button>
            <button type="button" onClick={() => window.location.reload()}>Перезагрузить страницу</button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export default ErrorBoundary;
