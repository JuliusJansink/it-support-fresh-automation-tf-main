import logging
import sys
from processor.fresh_service import request_and_store


def __init_logging():
    logger = logging.getLogger()
    logger.addHandler(logging.StreamHandler(sys.stdout))
    logger.setLevel(logging.INFO)
    logging.info("logging initiated")


if __name__ == "__main__":
    """Entry point for Cloud Run Job"""
    try:
        __init_logging()
        logging.info("Starting FreshService export job")
        
        request_and_store()
        
        logging.info("Job completed successfully")
        sys.exit(0)
    except Exception as exc:
        logging.error("Job failed with error:", exc_info=True)
        sys.exit(1)
