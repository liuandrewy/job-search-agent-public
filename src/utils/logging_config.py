"""Logging configuration for job search agent.

Sets up structured logging with consistent formatting across all modules.
"""

import io
import logging
import os
import sys
from typing import Optional

# Standard log format
LOG_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
DATE_FORMAT = '%Y-%m-%d %H:%M:%S'

# Libraries to quiet down
NOISY_LOGGERS = [
    'urllib3',
    'httpx',
    'httpcore',
    'supabase',
    'postgrest',
    'openai',
    'httpx._client',
]


def setup_logging(
    level: Optional[str] = None,
    format_string: Optional[str] = None
) -> None:
    """
    Configure logging for the application.

    Sets up the root logger with appropriate formatting and level.
    Quiets noisy third-party libraries.

    Args:
        level: Log level string (DEBUG, INFO, WARNING, ERROR).
               Defaults to LOG_LEVEL from config.
        format_string: Custom format string. Defaults to standard format.

    Example:
        >>> from src.utils import setup_logging
        >>> setup_logging()  # Uses default INFO level
        >>> setup_logging(level='DEBUG')  # Enable debug output
    """
    # Determine log level
    log_level = level or os.environ.get('LOG_LEVEL', 'INFO')
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    # Create UTF-8 compatible stream (handles Unicode on Windows cp1252)
    utf8_stream = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', line_buffering=True)

    # Configure root logger
    logging.basicConfig(
        level=numeric_level,
        format=format_string or LOG_FORMAT,
        datefmt=DATE_FORMAT,
        handlers=[
            logging.StreamHandler(utf8_stream)
        ],
        force=True  # Override any existing configuration
    )

    # Quiet noisy libraries
    for logger_name in NOISY_LOGGERS:
        logging.getLogger(logger_name).setLevel(logging.WARNING)

    # Log the configuration
    logger = logging.getLogger(__name__)
    logger.debug(f"Logging configured at {log_level} level")


def get_logger(name: str) -> logging.Logger:
    """
    Get a logger instance for a module.

    Convenience function that ensures setup_logging has been called.

    Args:
        name: Logger name (typically __name__ from the calling module)

    Returns:
        Configured logger instance

    Example:
        >>> logger = get_logger(__name__)
        >>> logger.info("Processing started")
    """
    return logging.getLogger(name)


class PipelineLogAdapter(logging.LoggerAdapter):
    """
    Logger adapter that includes pipeline run context.

    Useful for including run_id in all log messages during a pipeline execution.

    Example:
        >>> base_logger = logging.getLogger(__name__)
        >>> logger = PipelineLogAdapter(base_logger, {'run_id': 'abc-123'})
        >>> logger.info("Processing jobs")  # Includes run_id in output
    """

    def process(self, msg, kwargs):
        """Add run context to log message."""
        run_id = self.extra.get('run_id', 'unknown')
        return f"[run:{run_id[:8]}] {msg}", kwargs
