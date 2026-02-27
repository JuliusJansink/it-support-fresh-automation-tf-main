import logging
import sys
from processor.tickets import fetch_and_store_tickets


def __init_logging():
    logger = logging.getLogger()
    logger.addHandler(logging.StreamHandler(sys.stdout))
    logger.setLevel(logging.INFO)
    logging.info("logging initiated")


if __name__ == "__main__":
    """Entry point for Cloud Run Job"""
    try:
        __init_logging()
        logging.info("Starting FreshService tickets processing job")
        
        fetch_and_store_tickets()
        
        logging.info("Job completed successfully")
        sys.exit(0)
    except Exception as exc:
        logging.error("Job failed with error:", exc_info=True)
        sys.exit(1)
